-- ============================================================================
-- Migration 05: Paginated get_behavior_timeline with search, date range,
-- live per-type counts, and OFFSET/LIMIT pagination.
-- ============================================================================

CREATE OR REPLACE FUNCTION public.get_behavior_timeline_v2(
  p_class_name text DEFAULT NULL,
  p_student_code text DEFAULT NULL,
  p_search text DEFAULT NULL,
  p_start_date date DEFAULT NULL,
  p_end_date date DEFAULT NULL,
  p_item_type text DEFAULT 'behavior',
  p_include_resolved boolean DEFAULT false,
  p_limit integer DEFAULT 50,
  p_offset integer DEFAULT 0
)
RETURNS jsonb
LANGUAGE sql
STABLE
SECURITY INVOKER
SET search_path = ''
AS $$
  WITH params AS (
    SELECT
      GREATEST(1, LEAST(COALESCE(p_limit, 50), 200)) AS lim,
      GREATEST(0, COALESCE(p_offset, 0)) AS off,
      CASE
        WHEN p_search IS NOT NULL AND trim(p_search) <> ''
        THEN '%' || lower(trim(p_search)) || '%'
        ELSE NULL
      END AS q
  ),
  beh_filtered AS (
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
    CROSS JOIN params p
    WHERE (p_class_name IS NULL OR p_class_name = '' OR b.class_name = p_class_name)
      AND (p_student_code IS NULL OR p_student_code = '' OR b.student_code = p_student_code)
      AND (p.q IS NULL OR lower(b.student_code) LIKE p.q OR lower(s.full_name) LIKE p.q)
      AND (p_start_date IS NULL OR b.record_date >= p_start_date)
      AND (p_end_date IS NULL OR b.record_date <= p_end_date)
      AND (p_include_resolved OR b.is_cleared = false)
  ),
  abs_filtered AS (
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
    CROSS JOIN params p
    WHERE (
        a.status = 'ไม่เข้าร่วม'
        OR (p_include_resolved AND a.status = 'ชดเชยแล้ว')
      )
      AND (p_class_name IS NULL OR p_class_name = '' OR a.class_name = p_class_name)
      AND (p_student_code IS NULL OR p_student_code = '' OR a.student_code = p_student_code)
      AND (p.q IS NULL OR lower(a.student_code) LIKE p.q OR lower(s.full_name) LIKE p.q)
      AND (p_start_date IS NULL OR a.record_date >= p_start_date)
      AND (p_end_date IS NULL OR a.record_date <= p_end_date)
  ),
  cnts AS (
    SELECT
      (SELECT count(*) FROM beh_filtered) AS beh_cnt,
      (SELECT count(*) FROM abs_filtered) AS abs_cnt
  ),
  selected AS (
    SELECT * FROM beh_filtered WHERE p_item_type IN ('all', 'behavior')
    UNION ALL
    SELECT * FROM abs_filtered WHERE p_item_type IN ('all', 'absence')
  ),
  page_rows AS (
    SELECT *
    FROM selected
    ORDER BY record_date DESC, created_at DESC, record_id DESC
    LIMIT (SELECT lim FROM params)
    OFFSET (SELECT off FROM params)
  )
  SELECT jsonb_build_object(
    'counts', jsonb_build_object(
      'behavior', (SELECT beh_cnt FROM cnts),
      'absence', (SELECT abs_cnt FROM cnts),
      'all', (SELECT beh_cnt + abs_cnt FROM cnts)
    ),
    'total', CASE
      WHEN p_item_type = 'behavior' THEN (SELECT beh_cnt FROM cnts)
      WHEN p_item_type = 'absence' THEN (SELECT abs_cnt FROM cnts)
      ELSE (SELECT beh_cnt + abs_cnt FROM cnts)
    END,
    'limit', (SELECT lim FROM params),
    'offset', (SELECT off FROM params),
    'has_more', (
      (SELECT off + lim FROM params) < CASE
        WHEN p_item_type = 'behavior' THEN (SELECT beh_cnt FROM cnts)
        WHEN p_item_type = 'absence' THEN (SELECT abs_cnt FROM cnts)
        ELSE (SELECT beh_cnt + abs_cnt FROM cnts)
      END
    ),
    'items', COALESCE((SELECT jsonb_agg(to_jsonb(page_rows)) FROM page_rows), '[]'::jsonb)
  );
$$;

REVOKE ALL ON FUNCTION public.get_behavior_timeline_v2(text, text, text, date, date, text, boolean, integer, integer)
  FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.get_behavior_timeline_v2(text, text, text, date, date, text, boolean, integer, integer)
  TO service_role;
