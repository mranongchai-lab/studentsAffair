-- ============================================================================
-- Migration 02: Exam Settings + Special Override + Exam Eligibility RPC
-- เกณฑ์เริ่มต้น: ขาดเกิน 40% (100% - ร้อยละไม่เข้าร่วม < 60%) = ไม่มีสิทธิ์สอบ
-- ============================================================================

CREATE TABLE IF NOT EXISTS public.exam_settings (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  term_id bigint NOT NULL UNIQUE REFERENCES public.academic_terms(id) ON DELETE CASCADE,
  exam_title text NOT NULL DEFAULT 'สอบปลายภาคเรียน ปีการศึกษา 2569',
  min_participation_percent numeric(5,2) NOT NULL DEFAULT 60.00
    CHECK (min_participation_percent >= 0 AND min_participation_percent <= 100),
  start_date date,
  end_date date,
  activity_filter text,
  updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TRIGGER trg_exam_settings_updated_at
  BEFORE UPDATE ON public.exam_settings
  FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

ALTER TABLE public.exam_settings ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.exam_settings FROM PUBLIC, anon, authenticated;

-- Add special override columns to exam_permissions (for Admin make-up activity approval)
ALTER TABLE public.exam_permissions
  ADD COLUMN IF NOT EXISTS override_approved boolean NOT NULL DEFAULT false,
  ADD COLUMN IF NOT EXISTS override_reason text,
  ADD COLUMN IF NOT EXISTS override_by bigint REFERENCES public.users(id) ON DELETE SET NULL,
  ADD COLUMN IF NOT EXISTS override_approver_name text,
  ADD COLUMN IF NOT EXISTS override_at timestamptz;

CREATE INDEX IF NOT EXISTS idx_exam_permissions_override_by
  ON public.exam_permissions (override_by);

-- Seed default settings for active academic term
INSERT INTO public.exam_settings (term_id, exam_title, min_participation_percent)
SELECT id, 'สอบปลายภาคเรียน ปีการศึกษา 2569', 60.00
FROM public.academic_terms
WHERE is_active = true
LIMIT 1
ON CONFLICT (term_id) DO NOTHING;

-- High-performance unified RPC for Exam Permission & Eligibility
CREATE OR REPLACE FUNCTION public.get_exam_eligibility_list(
  p_class_name text DEFAULT NULL,
  p_student_code text DEFAULT NULL
)
RETURNS TABLE (
  student_code text,
  full_name text,
  class_name text,
  total_days bigint,
  absent_count bigint,
  absent_percent numeric(5,2),
  participation_percent numeric(5,2),
  min_participation_percent numeric(5,2),
  exam_title text,
  checks jsonb,
  raw_status text,
  override_approved boolean,
  override_reason text,
  override_approver_name text,
  override_at timestamptz,
  approver_name text,
  approved_at timestamptz,
  note text,
  is_activity_eligible boolean,
  all_6_passed boolean,
  effective_status text
)
LANGUAGE sql
STABLE
SECURITY INVOKER
SET search_path = ''
AS $$
  WITH active_term AS (
    SELECT t.id AS term_id,
           COALESCE(es.exam_title, 'สอบปลายภาคเรียน ปีการศึกษา 2569') AS exam_title,
           COALESCE(es.min_participation_percent, 60.00) AS min_pct,
           es.start_date,
           es.end_date,
           es.activity_filter
    FROM public.academic_terms t
    LEFT JOIN public.exam_settings es ON es.term_id = t.id
    WHERE t.is_active = true
    LIMIT 1
  ),
  att AS (
    SELECT
      a.student_code,
      count(*) AS total_days,
      count(*) FILTER (WHERE a.status = 'ไม่เข้าร่วม') AS absent_count
    FROM public.attendance_records a
    CROSS JOIN active_term cfg
    WHERE (cfg.start_date IS NULL OR a.record_date >= cfg.start_date)
      AND (cfg.end_date IS NULL OR a.record_date <= cfg.end_date)
      AND (cfg.activity_filter IS NULL OR cfg.activity_filter = '' OR a.activity = cfg.activity_filter)
    GROUP BY a.student_code
  ),
  calc AS (
    SELECT
      s.student_code,
      s.full_name,
      s.class_name,
      COALESCE(att.total_days, 0) AS total_days,
      COALESCE(att.absent_count, 0) AS absent_count,
      CASE
        WHEN COALESCE(att.total_days, 0) = 0 THEN 0.00
        ELSE round((COALESCE(att.absent_count, 0)::numeric * 100.0) / att.total_days::numeric, 2)
      END AS absent_percent,
      CASE
        WHEN COALESCE(att.total_days, 0) = 0 THEN 100.00
        ELSE round(100.00 - ((COALESCE(att.absent_count, 0)::numeric * 100.0) / att.total_days::numeric), 2)
      END AS participation_percent,
      cfg.min_pct AS min_participation_percent,
      cfg.exam_title,
      COALESCE(
        ep.checks,
        '{"hair":false,"shirt":false,"pants":false,"shoes":false,"belt":false,"nails":false}'::jsonb
      ) AS checks,
      COALESCE(ep.status, 'pending') AS raw_status,
      COALESCE(ep.override_approved, false) AS override_approved,
      ep.override_reason,
      ep.override_approver_name,
      ep.override_at,
      ep.approver_name,
      ep.approved_at,
      ep.note
    FROM public.students s
    CROSS JOIN active_term cfg
    LEFT JOIN att ON att.student_code = s.student_code
    LEFT JOIN public.exam_permissions ep
      ON ep.student_code = s.student_code AND ep.term_id = cfg.term_id
    WHERE s.is_active = true
      AND (p_class_name IS NULL OR p_class_name = '' OR s.class_name = p_class_name)
      AND (p_student_code IS NULL OR p_student_code = '' OR s.student_code = p_student_code)
  )
  SELECT
    c.student_code,
    c.full_name,
    c.class_name,
    c.total_days,
    c.absent_count,
    c.absent_percent,
    c.participation_percent,
    c.min_participation_percent,
    c.exam_title,
    c.checks,
    c.raw_status,
    c.override_approved,
    c.override_reason,
    c.override_approver_name,
    c.override_at,
    c.approver_name,
    c.approved_at,
    c.note,
    (c.participation_percent >= c.min_participation_percent OR c.override_approved) AS is_activity_eligible,
    (
      COALESCE((c.checks->>'hair')::boolean, false)
      AND COALESCE((c.checks->>'shirt')::boolean, false)
      AND COALESCE((c.checks->>'pants')::boolean, false)
      AND COALESCE((c.checks->>'shoes')::boolean, false)
      AND COALESCE((c.checks->>'belt')::boolean, false)
      AND COALESCE((c.checks->>'nails')::boolean, false)
    ) AS all_6_passed,
    CASE
      WHEN NOT (c.participation_percent >= c.min_participation_percent OR c.override_approved) THEN 'ineligible'
      WHEN c.raw_status = 'denied' THEN 'denied'
      WHEN c.raw_status = 'permitted' THEN 'permitted'
      ELSE 'pending'
    END AS effective_status
  FROM calc c
  ORDER BY c.class_name, c.student_code;
$$;

REVOKE ALL ON FUNCTION public.get_exam_eligibility_list(text, text) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.get_exam_eligibility_list(text, text) TO service_role;
