-- ============================================================================
-- ระบบงานกิจการนักเรียน โรงเรียนเทพอุดมวิทยา (PostgreSQL / Supabase)
-- ออกแบบให้รองรับ:
--   เฟส 1: เช็คชื่อ + บันทึกพฤติกรรม + สถิติ/รายงานวัน + หน้าตรวจสอบผู้ปกครอง (PIN 4 หลัก)
--   เฟส 2: ระบบตรวจระเบียบ 6 จุด และบัตรอนุญาตเข้าห้องสอบ (QR Code)
-- ความปลอดภัย:
--   เปิด RLS ทุกตารางและปิดสิทธิ์ anon/authenticated (เข้าถึงผ่าน Railway Backend เท่านั้น)
-- ============================================================================

-- 1. Helper trigger for updated_at
CREATE OR REPLACE FUNCTION public.set_updated_at()
RETURNS trigger
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = ''
AS $$
BEGIN
  NEW.updated_at = now();
  RETURN NEW;
END;
$$;

-- 2. Academic Terms (ปีการศึกษา/ภาคเรียน)
CREATE TABLE IF NOT EXISTS public.academic_terms (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  academic_year integer NOT NULL,
  term integer NOT NULL CHECK (term IN (1, 2, 3)),
  label text NOT NULL,
  is_active boolean NOT NULL DEFAULT false,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (academic_year, term)
);

-- 3. Staff / Teacher Accounts (จัดการโดย Admin)
CREATE TABLE IF NOT EXISTS public.users (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  username text NOT NULL UNIQUE CHECK (username = lower(trim(username)) AND length(username) >= 3),
  password_hash text NOT NULL,
  full_name text NOT NULL,
  role text NOT NULL CHECK (role IN ('admin', 'teacher')),
  is_active boolean NOT NULL DEFAULT true,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TRIGGER trg_users_updated_at
  BEFORE UPDATE ON public.users
  FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

-- 4. Master Student Roster (ทะเบียนนักเรียนกลาง + PIN 4 หลักสำหรับผู้ปกครอง)
CREATE TABLE IF NOT EXISTS public.students (
  student_code text PRIMARY KEY CHECK (length(trim(student_code)) > 0),
  full_name text NOT NULL,
  class_name text NOT NULL,
  verify_code text NOT NULL CHECK (verify_code ~ '^[0-9]{4}$'),
  is_active boolean NOT NULL DEFAULT true,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TRIGGER trg_students_updated_at
  BEFORE UPDATE ON public.students
  FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

CREATE INDEX IF NOT EXISTS idx_students_class_active
  ON public.students (class_name, is_active, student_code);

-- 5. Attendance Records (ประวัติเช็คชื่อทุกห้องรวมกัน + กันเช็คซ้ำวันเดียวกัน)
CREATE TABLE IF NOT EXISTS public.attendance_records (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  student_code text NOT NULL REFERENCES public.students(student_code) ON UPDATE CASCADE ON DELETE RESTRICT,
  term_id bigint NOT NULL REFERENCES public.academic_terms(id) ON DELETE RESTRICT,
  record_date date NOT NULL,
  class_name text NOT NULL,
  activity text NOT NULL CHECK (length(trim(activity)) > 0),
  status text NOT NULL CHECK (status IN ('เข้าร่วม', 'ไม่เข้าร่วม', 'ลาป่วย', 'ลากิจ')),
  recorded_by bigint REFERENCES public.users(id) ON DELETE SET NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (student_code, record_date, activity)
);

CREATE TRIGGER trg_attendance_updated_at
  BEFORE UPDATE ON public.attendance_records
  FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

CREATE INDEX IF NOT EXISTS idx_attendance_student_date
  ON public.attendance_records (student_code, record_date DESC);

CREATE INDEX IF NOT EXISTS idx_attendance_date_class
  ON public.attendance_records (record_date DESC, class_name, activity);

CREATE INDEX IF NOT EXISTS idx_attendance_class_status
  ON public.attendance_records (class_name, status, record_date DESC);

CREATE INDEX IF NOT EXISTS idx_attendance_term_id
  ON public.attendance_records (term_id);

CREATE INDEX IF NOT EXISTS idx_attendance_recorded_by
  ON public.attendance_records (recorded_by);

-- 6. Behavior Rules (เกณฑ์พฤติกรรมปรับแต่งได้จากหน้า Admin)
CREATE TABLE IF NOT EXISTS public.behavior_rules (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  code integer UNIQUE,
  title text NOT NULL UNIQUE,
  default_points integer NOT NULL,
  category text NOT NULL DEFAULT 'ระเบียบทั่วไป',
  is_active boolean NOT NULL DEFAULT true,
  created_at timestamptz NOT NULL DEFAULT now()
);

-- 7. Behavior Logs (ประวัติพฤติกรรมหัก/เพิ่มคะแนน)
CREATE TABLE IF NOT EXISTS public.behavior_logs (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  student_code text NOT NULL REFERENCES public.students(student_code) ON UPDATE CASCADE ON DELETE RESTRICT,
  term_id bigint NOT NULL REFERENCES public.academic_terms(id) ON DELETE RESTRICT,
  record_date date NOT NULL,
  class_name text NOT NULL,
  rule_id bigint REFERENCES public.behavior_rules(id) ON DELETE SET NULL,
  behavior_text text NOT NULL,
  points integer NOT NULL,
  note text,
  recorded_by bigint REFERENCES public.users(id) ON DELETE SET NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_behavior_student_date
  ON public.behavior_logs (student_code, record_date DESC);

CREATE INDEX IF NOT EXISTS idx_behavior_date_class
  ON public.behavior_logs (record_date DESC, class_name);

CREATE INDEX IF NOT EXISTS idx_behavior_term_id
  ON public.behavior_logs (term_id);

CREATE INDEX IF NOT EXISTS idx_behavior_rule_id
  ON public.behavior_logs (rule_id);

CREATE INDEX IF NOT EXISTS idx_behavior_recorded_by
  ON public.behavior_logs (recorded_by);

-- 8. Exam Permissions (เตรียมไว้รองรับเฟส 2: ตรวจระเบียบ 6 จุด + บัตรเข้าสอบ QR)
CREATE TABLE IF NOT EXISTS public.exam_permissions (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  student_code text NOT NULL REFERENCES public.students(student_code) ON UPDATE CASCADE ON DELETE RESTRICT,
  term_id bigint NOT NULL REFERENCES public.academic_terms(id) ON DELETE RESTRICT,
  checks jsonb NOT NULL DEFAULT '{"hair":false,"shirt":false,"pants":false,"shoes":false,"belt":false,"nails":false}'::jsonb,
  status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'permitted', 'denied')),
  approver_name text,
  approved_by bigint REFERENCES public.users(id) ON DELETE SET NULL,
  approved_at timestamptz,
  note text,
  updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (student_code, term_id)
);

CREATE TRIGGER trg_exam_permissions_updated_at
  BEFORE UPDATE ON public.exam_permissions
  FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

CREATE INDEX IF NOT EXISTS idx_exam_permissions_term_status
  ON public.exam_permissions (term_id, status);

CREATE INDEX IF NOT EXISTS idx_exam_permissions_approved_by
  ON public.exam_permissions (approved_by);

-- ============================================================================
-- Row Level Security (RLS) - ล็อกทุกตารางไม่ให้เข้าถึงจากฝั่ง Client สาธารณะ
-- ให้ Railway Backend เชื่อมต่อด้วย service_role key เท่านั้น
-- ============================================================================
ALTER TABLE public.academic_terms ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.users ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.students ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.attendance_records ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.behavior_rules ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.behavior_logs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.exam_permissions ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON public.academic_terms FROM PUBLIC, anon, authenticated;
REVOKE ALL ON public.users FROM PUBLIC, anon, authenticated;
REVOKE ALL ON public.students FROM PUBLIC, anon, authenticated;
REVOKE ALL ON public.attendance_records FROM PUBLIC, anon, authenticated;
REVOKE ALL ON public.behavior_rules FROM PUBLIC, anon, authenticated;
REVOKE ALL ON public.behavior_logs FROM PUBLIC, anon, authenticated;
REVOKE ALL ON public.exam_permissions FROM PUBLIC, anon, authenticated;

-- ============================================================================
-- High-Performance Reporting RPC Functions (SECURITY INVOKER, service_role only)
-- ============================================================================

CREATE OR REPLACE FUNCTION public.get_dashboard_overview(p_date date DEFAULT current_date)
RETURNS jsonb
LANGUAGE sql
STABLE
SECURITY INVOKER
SET search_path = ''
AS $$
  WITH stu AS (
    SELECT
      count(*) FILTER (WHERE is_active) AS active_students,
      count(*) AS total_students
    FROM public.students
  ),
  att_all AS (
    SELECT count(*) AS total_attendance FROM public.attendance_records
  ),
  att_today AS (
    SELECT
      count(*) AS total_today,
      count(*) FILTER (WHERE status = 'เข้าร่วม') AS present_today,
      count(*) FILTER (WHERE status = 'ไม่เข้าร่วม') AS absent_today,
      count(*) FILTER (WHERE status = 'ลาป่วย') AS sick_today,
      count(*) FILTER (WHERE status = 'ลากิจ') AS personal_today
    FROM public.attendance_records
    WHERE record_date = p_date
  ),
  beh_all AS (
    SELECT
      count(*) AS total_behaviors,
      count(*) FILTER (WHERE record_date = p_date) AS today_behaviors
    FROM public.behavior_logs
  ),
  cls AS (
    SELECT jsonb_agg(
      jsonb_build_object(
        'class_name', class_name,
        'student_count', cnt
      ) ORDER BY class_name
    ) AS class_list
    FROM (
      SELECT class_name, count(*) AS cnt
      FROM public.students
      WHERE is_active = true
      GROUP BY class_name
    ) c
  )
  SELECT jsonb_build_object(
    'date', p_date,
    'active_students', (SELECT active_students FROM stu),
    'total_students', (SELECT total_students FROM stu),
    'total_attendance', (SELECT total_attendance FROM att_all),
    'total_behaviors', (SELECT total_behaviors FROM beh_all),
    'today_behaviors', (SELECT today_behaviors FROM beh_all),
    'today_attendance', (SELECT total_today FROM att_today),
    'today_present', (SELECT present_today FROM att_today),
    'today_absent', (SELECT absent_today FROM att_today),
    'today_sick', (SELECT sick_today FROM att_today),
    'today_personal', (SELECT personal_today FROM att_today),
    'classes', COALESCE((SELECT class_list FROM cls), '[]'::jsonb)
  );
$$;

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
      count(*) FILTER (WHERE a.status = 'เข้าร่วม') AS present_count,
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
  WITH att_filtered AS (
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
    'by_class', COALESCE((SELECT rows FROM by_class), '[]'::jsonb),
    'non_present_students', COALESCE((SELECT rows FROM absent_list), '[]'::jsonb),
    'behaviors', COALESCE((SELECT rows FROM beh_list), '[]'::jsonb)
  );
$$;

REVOKE ALL ON FUNCTION public.get_dashboard_overview(date) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.get_class_stats(text, date, date, text) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.get_daily_report(date, text) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.set_updated_at() FROM PUBLIC, anon, authenticated;

GRANT EXECUTE ON FUNCTION public.get_dashboard_overview(date) TO service_role;
GRANT EXECUTE ON FUNCTION public.get_class_stats(text, date, date, text) TO service_role;
GRANT EXECUTE ON FUNCTION public.get_daily_report(date, text) TO service_role;

-- ============================================================================
-- Seed Initial Data: Active Term, Test Staff Accounts, Behavior Rules
-- ============================================================================

INSERT INTO public.academic_terms (academic_year, term, label, is_active)
VALUES (2569, 1, 'ปีการศึกษา 2569', true)
ON CONFLICT (academic_year, term) DO NOTHING;

-- Initial test accounts:
--   admin   / Admin@2569
--   teacher / Teacher@2569
INSERT INTO public.users (username, password_hash, full_name, role, is_active)
VALUES
  ('admin',   'pbkdf2_sha256$310000$7791d5359f41a8f4aba513c48e474374$d77180768206d22aa32044b60f64b9d6b0cd3ef7fa09b427b873f3d297065d19', 'ผู้ดูแลระบบ (Admin)', 'admin', true),
  ('teacher', 'pbkdf2_sha256$310000$f22cf9d550269e3c3b9666db1a367b1f$3f9165610fbffeed517ce52b54a02a584dd2dffbbd15abfe411ece0593424114', 'ครูผู้สอน (ทดสอบ)',   'teacher', true)
ON CONFLICT (username) DO NOTHING;

-- Standard Behavior Rules (ปรับคำสะกดให้ถูกต้องแล้ว)
INSERT INTO public.behavior_rules (code, title, default_points, category)
VALUES
  (1,  'แต่งกายไม่ถูกระเบียบ', -3, 'การแต่งกายและทรงผม'),
  (2,  'ผมยาว ทรงผมผิดระเบียบโรงเรียน', -3, 'การแต่งกายและทรงผม'),
  (3,  'เพนต์เล็บ ทาเล็บ หรือแต่งหน้าเกินสมควร', -2, 'การแต่งกายและทรงผม'),
  (4,  'ไม่เข้าร่วมกิจกรรมหน้าเสาธงหรือกิจกรรมโรงเรียน', -2, 'การเข้าร่วมกิจกรรม'),
  (5,  'กิริยา วาจาไม่สุภาพ ต่อผู้อื่น', -1, 'มารยาทและวินัย'),
  (6,  'กระด้างกระเดื้อง ไม่ให้ความร่วมมือ', -1, 'มารยาทและวินัย'),
  (7,  'ส่งเสียงดัง โดยไม่มีเหตุผลสมควร', -2, 'มารยาทและวินัย'),
  (8,  'ออกนอกบริเวณโดยไม่ได้รับอนุญาต', -3, 'ความปลอดภัยและวินัย'),
  (9,  'สูบบุหรี่ หรือบุหรี่ไฟฟ้า (พอต)', -10, 'พฤติกรรมร้ายแรง'),
  (10, 'หนีเรียน หรือโดดเรียน', -5, 'การเรียน'),
  (11, 'มาโรงเรียนสายโดยไม่มีเหตุผลอันควร', -1, 'เวลาเรียน'),
  (12, 'ใช้โทรศัพท์มือถือในเวลาเรียนโดยไม่ได้รับอนุญาต', -2, 'การเรียน'),
  (13, 'ทะเลาะวิวาท หรือทำร้ายร่างกายผู้อื่น', -15, 'พฤติกรรมร้ายแรง'),
  (14, 'ทำลายทรัพย์สินของทางราชการหรือผู้อื่น', -10, 'ทรัพย์สิน'),
  (15, 'ขับขี่รถจักรยานยนต์เสียงดังหรือประมาทหวาดเสียว', -5, 'ความปลอดภัยและวินัย'),
  (16, 'ทิ้งขยะไม่เป็นที่ หรือไม่รักษาความสะอาด', -1, 'ความรับผิดชอบ'),
  (17, 'ลักขโมยทรัพย์สินของผู้อื่น', -20, 'พฤติกรรมร้ายแรง'),
  (18, 'ทุจริตในการสอบ', -10, 'การเรียน'),
  (19, 'แสดงพฤติกรรมชู้สาวไม่เหมาะสมในโรงเรียน', -5, 'มารยาทและวินัย'),
  (20, 'เล่นการพนันทุกชนิดในโรงเรียน', -10, 'พฤติกรรมร้ายแรง'),
  (21, 'พกพาอาวุธหรือสิ่งของอันตรายมาโรงเรียน', -20, 'พฤติกรรมร้ายแรง'),
  (22, 'ดื่มเครื่องดื่มแอลกอฮอล์หรือยุ่งเกี่ยวกับสารเสพติด', -20, 'พฤติกรรมร้ายแรง'),
  (23, 'กลั่นแกล้ง หรือบูลลี่เพื่อนนักเรียน', -5, 'มารยาทและวินัย'),
  (24, 'ไม่ส่งงานหรือไม่รับผิดชอบหน้าที่ที่ได้รับมอบหมาย', -1, 'ความรับผิดชอบ'),
  (25, 'บำเพ็ญประโยชน์ ช่วยเหลืองานโรงเรียน (เพิ่มคะแนน)', 5, 'จิตอาสา/ความดี'),
  (26, 'สร้างชื่อเสียงให้โรงเรียน (เพิ่มคะแนน)', 10, 'จิตอาสา/ความดี')
ON CONFLICT (title) DO NOTHING;
