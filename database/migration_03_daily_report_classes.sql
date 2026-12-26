-- ============================================================================
-- Migration 03: Enhance get_daily_report to return completed_classes,
-- pending_classes, and class_completion summary across all active classrooms.
-- ============================================================================

CREATE OR REPLACE FUNCTION public.get_daily_report(
  p_date date,
  p_activity text DEFAULT NULL
)
RETURNS jsonb
LANGUAGE sql
STABLE
SECURITY INVOKER
SET search_path = ''
AS $$
  WITH all_classes AS (
    SELECT
      class_name,
      count(*) AS total_students
    FROM public.students
    WHERE is_active = true
    GROUP BY class_name
  ),
  att_filtered AS (
    SELECT a.*, s.full_name
    FROM public.attendance_records a
    JOIN public.students s ON s.student_code = a.student_code
    WHERE a.record_date = p_date
      AND (p_activity IS NULL OR p_activity = '' OR a.activity = p_activity)
  ),
  summary AS (
    SELECT
      count(*) AS total,
      count(*) FILTER (WHERE status = 'เข้าร่วม') AS present,
      count(*) FILTER (WHERE status = 'ไม่เข้าร่วม') AS absent,
      count(*) FILTER (WHERE status = 'ลาป่วย') AS sick,
      count(*) FILTER (WHERE status = 'ลากิจ') AS personal
    FROM att_filtered
  ),
  class_agg AS (
    SELECT
      ac.class_name,
      ac.total_students,
      count(a.id) AS checked_count,
      count(DISTINCT a.student_code) AS unique_students_checked,
      count(*) FILTER (WHERE a.status = 'เข้าร่วม') AS present,
      count(*) FILTER (WHERE a.status = 'ไม่เข้าร่วม') AS absent,
      count(*) FILTER (WHERE a.status = 'ลาป่วย') AS sick,
      count(*) FILTER (WHERE a.status = 'ลากิจ') AS personal,
      COALESCE(
        string_agg(DISTINCT a.activity, ', ' ORDER BY a.activity),
        ''
      ) AS activities
    FROM all_classes ac
    LEFT JOIN att_filtered a ON a.class_name = ac.class_name
    GROUP BY ac.class_name, ac.total_students
  ),
  by_class AS (
    SELECT jsonb_agg(
      jsonb_build_object(
        'class_name', class_name,
        'activity', activity,
        'total', total,
        'present', present,
        'absent', absent,
        'sick', sick,
        'personal', personal
      ) ORDER BY class_name, activity
    ) AS rows
    FROM (
      SELECT
        class_name,
        activity,
        count(*) AS total,
        count(*) FILTER (WHERE status = 'เข้าร่วม') AS present,
        count(*) FILTER (WHERE status = 'ไม่เข้าร่วม') AS absent,
        count(*) FILTER (WHERE status = 'ลาป่วย') AS sick,
        count(*) FILTER (WHERE status = 'ลากิจ') AS personal
      FROM att_filtered
      GROUP BY class_name, activity
    ) g
  ),
  completed_classes AS (
    SELECT jsonb_agg(
      jsonb_build_object(
        'class_name', class_name,
        'total_students', total_students,
        'checked_count', checked_count,
        'unique_students_checked', unique_students_checked,
        'activities', activities,
        'present', present,
        'absent', absent,
        'sick', sick,
        'personal', personal,
        'is_completed', true
      ) ORDER BY class_name
    ) AS rows
    FROM class_agg
    WHERE checked_count > 0
  ),
  pending_classes AS (
    SELECT jsonb_agg(
      jsonb_build_object(
        'class_name', class_name,
        'total_students', total_students,
        'checked_count', 0,
        'unique_students_checked', 0,
        'activities', '',
        'present', 0,
        'absent', 0,
        'sick', 0,
        'personal', 0,
        'is_completed', false
      ) ORDER BY class_name
    ) AS rows
    FROM class_agg
    WHERE checked_count = 0
  ),
  class_completion AS (
    SELECT jsonb_build_object(
      'total_classes', count(*),
      'completed_count', count(*) FILTER (WHERE checked_count > 0),
      'pending_count', count(*) FILTER (WHERE checked_count = 0)
    ) AS info
    FROM class_agg
  ),
  absent_list AS (
    SELECT jsonb_agg(
      jsonb_build_object(
        'student_code', student_code,
        'full_name', full_name,
        'class_name', class_name,
        'activity', activity,
        'status', status
      ) ORDER BY class_name, student_code
    ) AS rows
    FROM att_filtered
    WHERE status <> 'เข้าร่วม'
  ),
  beh_list AS (
    SELECT jsonb_agg(
      jsonb_build_object(
        'id', b.id,
        'student_code', b.student_code,
        'full_name', s.full_name,
        'class_name', b.class_name,
        'behavior_text', b.behavior_text,
        'points', b.points,
        'note', b.note
      ) ORDER BY b.class_name, b.student_code
    ) AS rows
    FROM public.behavior_logs b
    JOIN public.students s ON s.student_code = b.student_code
    WHERE b.record_date = p_date
  )
  SELECT jsonb_build_object(
    'date', p_date,
    'activity', COALESCE(p_activity, ''),
    'summary', (SELECT to_jsonb(summary) FROM summary),
    'class_completion', (SELECT info FROM class_completion),
    'completed_classes', COALESCE((SELECT rows FROM completed_classes), '[]'::jsonb),
    'pending_classes', COALESCE((SELECT rows FROM pending_classes), '[]'::jsonb),
    'by_class', COALESCE((SELECT rows FROM by_class), '[]'::jsonb),
    'non_present_students', COALESCE((SELECT rows FROM absent_list), '[]'::jsonb),
    'behaviors', COALESCE((SELECT rows FROM beh_list), '[]'::jsonb)
  );
$$;

REVOKE ALL ON FUNCTION public.get_daily_report(date, text) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.get_daily_report(date, text) TO service_role;
