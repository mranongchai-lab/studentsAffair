-- ============================================================================
-- Migration 04: Remediation status ('ชดเชยแล้ว') + Behavior clearing audit
-- + Unified Behavior & Absence Timeline RPC
-- ============================================================================

-- 1. Allow 'ชดเชยแล้ว' in attendance_records.status and add remediation audit fields
ALTER TABLE public.attendance_records
  DROP CONSTRAINT IF EXISTS attendance_records_status_check;

ALTER TABLE public.attendance_records
  ADD CONSTRAINT attendance_records_status_check
  CHECK (status IN ('เข้าร่วม', 'ไม่เข้าร่วม', 'ลาป่วย', 'ลากิจ', 'ชดเชยแล้ว'));

ALTER TABLE public.attendance_records
  ADD COLUMN IF NOT EXISTS remediated_note text,
  ADD COLUMN IF NOT EXISTS remediated_by bigint REFERENCES public.users(id) ON DELETE SET NULL,
  ADD COLUMN IF NOT EXISTS remediated_at timestamptz;

CREATE INDEX IF NOT EXISTS idx_attendance_remediated_by
  ON public.attendance_records (remediated_by);

CREATE INDEX IF NOT EXISTS idx_attendance_absent_date
  ON public.attendance_records (record_date DESC, class_name, student_code)
  WHERE status = 'ไม่เข้าร่วม';

-- 2. Add clearing/remediation audit fields to behavior_logs
ALTER TABLE public.behavior_logs
  ADD COLUMN IF NOT EXISTS original_points integer,
  ADD COLUMN IF NOT EXISTS is_cleared boolean NOT NULL DEFAULT false,
  ADD COLUMN IF NOT EXISTS cleared_note text,
  ADD COLUMN IF NOT EXISTS cleared_by bigint REFERENCES public.users(id) ON DELETE SET NULL,
  ADD COLUMN IF NOT EXISTS cleared_at timestamptz;

CREATE INDEX IF NOT EXISTS idx_behavior_cleared_by
  ON public.behavior_logs (cleared_by);

-- 3. Update get_class_stats so 'ชดเชยแล้ว' counts as present (not absent)
CREATE OR REPLACE FUNCTION public.get_class_stats(
  p_class_name text DEFAULT NULL,
  p_start_date date DEFAULT NULL,
  p_end_date date DEFAULT NULL,
  p_activity text DEFAULT NULL
)
RETURNS TABLE (
  student_code text,
  full_name text,
  class_name text,
  total_days bigint,
  present_count bigint,
  absent_count bigint,
  sick_count bigint,
  personal_count bigint,
  absent_percent numeric(5,2),
  behavior_count bigint,
  behavior_points bigint
)
LANGUAGE sql
STABLE
SECURITY INVOKER
SET search_path = ''
AS $$
  WITH att AS (
    SELECT
      a.student_code,
      count(*) AS total_days,
      count(*) FILTER (WHERE a.status IN ('เข้าร่วม', 'ชดเชยแล้ว')) AS present_count,
      count(*) FILTER (WHERE a.status = 'ไม่เข้าร่วม') AS absent_count,
      count(*) FILTER (WHERE a.status = 'ลาป่วย') AS sick_count,
      count(*) FILTER (WHERE a.status = 'ลากิจ') AS personal_count
    FROM public.attendance_records a
    WHERE (p_start_date IS NULL OR a.record_date >= p_start_date)
      AND (p_end_date IS NULL OR a.record_date <= p_end_date)
      AND (p_activity IS NULL OR p_activity = '' OR a.activity = p_activity)
    GROUP BY a.student_code
  ),
  beh AS (
    SELECT
      b.student_code,
      count(*) AS behavior_count,
      COALESCE(sum(b.points), 0) AS behavior_points
    FROM public.behavior_logs b
    WHERE (p_start_date IS NULL OR b.record_date >= p_start_date)
      AND (p_end_date IS NULL OR b.record_date <= p_end_date)
    GROUP BY b.student_code
  )
  SELECT
    s.student_code,
    s.full_name,
    s.class_name,
    COALESCE(att.total_days, 0) AS total_days,
    COALESCE(att.present_count, 0) AS present_count,
    COALESCE(att.absent_count, 0) AS absent_count,
    COALESCE(att.sick_count, 0) AS sick_count,
    COALESCE(att.personal_count, 0) AS personal_count,
    CASE
      WHEN COALESCE(att.total_days, 0) = 0 THEN 0.00
      ELSE round((COALESCE(att.absent_count, 0)::numeric * 100.0) / att.total_days::numeric, 2)
    END AS absent_percent,
    COALESCE(beh.behavior_count, 0) AS behavior_count,
    COALESCE(beh.behavior_points, 0) AS behavior_points
  FROM public.students s
  LEFT JOIN att ON att.student_code = s.student_code
  LEFT JOIN beh ON beh.student_code = s.student_code
  WHERE s.is_active = true
    AND (p_class_name IS NULL OR p_class_name = '' OR s.class_name = p_class_name)
  ORDER BY s.class_name, s.student_code;
$$;

-- 4. Update get_daily_report so 'ชดเชยแล้ว' counts as present & is excluded from non_present_students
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
      count(*) FILTER (WHERE status IN ('เข้าร่วม', 'ชดเชยแล้ว')) AS present,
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
      count(*) FILTER (WHERE a.status IN ('เข้าร่วม', 'ชดเชยแล้ว')) AS present,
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
        count(*) FILTER (WHERE status IN ('เข้าร่วม', 'ชดเชยแล้ว')) AS present,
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
    WHERE status NOT IN ('เข้าร่วม', 'ชดเชยแล้ว')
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
        'note', b.note,
        'is_cleared', b.is_cleared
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

-- 5. Unified Behavior + Absence Timeline RPC (sorted newest first)
CREATE OR REPLACE FUNCTION public.get_behavior_timeline(
  p_class_name text DEFAULT NULL,
  p_student_code text DEFAULT NULL,
  p_item_type text DEFAULT 'all',
  p_include_resolved boolean DEFAULT false,
  p_limit integer DEFAULT 150
)
RETURNS TABLE (
  item_type text,
  record_id bigint,
  record_date date,
  created_at timestamptz,
  class_name text,
  student_code text,
  full_name text,
  title text,
  note text,
  points integer,
  original_points integer,
  status text,
  is_resolved boolean,
  resolved_note text,
  resolved_at timestamptz
)
LANGUAGE sql
STABLE
SECURITY INVOKER
SET search_path = ''
AS $$
  WITH merged AS (
    SELECT
      'behavior'::text AS item_type,
      b.id AS record_id,
      b.record_date,
      b.created_at,
      b.class_name,
      b.student_code,
      s.full_name,
      b.behavior_text AS title,
      b.note,
      b.points,
      COALESCE(b.original_points, b.points) AS original_points,
      CASE WHEN b.is_cleared THEN 'แก้ไขแล้ว' ELSE 'พฤติกรรม' END AS status,
      b.is_cleared AS is_resolved,
      b.cleared_note AS resolved_note,
      b.cleared_at AS resolved_at
    FROM public.behavior_logs b
    JOIN public.students s ON s.student_code = b.student_code
    WHERE (p_item_type = 'all' OR p_item_type = 'behavior')
      AND (p_class_name IS NULL OR p_class_name = '' OR b.class_name = p_class_name)
      AND (p_student_code IS NULL OR p_student_code = '' OR b.student_code = p_student_code)
      AND (p_include_resolved OR b.is_cleared = false)

    UNION ALL

    SELECT
      'absence'::text AS item_type,
      a.id AS record_id,
      a.record_date,
      a.created_at,
      a.class_name,
      a.student_code,
      s.full_name,
      ('ไม่เข้าร่วม: ' || a.activity)::text AS title,
      NULL::text AS note,
      0::integer AS points,
      0::integer AS original_points,
      a.status,
      (a.status = 'ชดเชยแล้ว') AS is_resolved,
      a.remediated_note AS resolved_note,
      a.remediated_at AS resolved_at
    FROM public.attendance_records a
    JOIN public.students s ON s.student_code = a.student_code
    WHERE (p_item_type = 'all' OR p_item_type = 'absence')
      AND (
        a.status = 'ไม่เข้าร่วม'
        OR (p_include_resolved AND a.status = 'ชดเชยแล้ว')
      )
      AND (p_class_name IS NULL OR p_class_name = '' OR a.class_name = p_class_name)
      AND (p_student_code IS NULL OR p_student_code = '' OR a.student_code = p_student_code)
  )
  SELECT *
  FROM merged
  ORDER BY record_date DESC, created_at DESC, record_id DESC
  LIMIT GREATEST(1, LEAST(COALESCE(p_limit, 150), 500));
$$;

REVOKE ALL ON FUNCTION public.get_class_stats(text, date, date, text) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.get_daily_report(date, text) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.get_behavior_timeline(text, text, text, boolean, integer) FROM PUBLIC, anon, authenticated;

GRANT EXECUTE ON FUNCTION public.get_class_stats(text, date, date, text) TO service_role;
GRANT EXECUTE ON FUNCTION public.get_daily_report(date, text) TO service_role;
GRANT EXECUTE ON FUNCTION public.get_behavior_timeline(text, text, text, boolean, integer) TO service_role;
