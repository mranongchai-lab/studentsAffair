"""
Read exported CSVs from `scripts/data_export/`, clean & deduplicate data,
assign random 4-digit parent verification PINs, print an audit summary,
and generate batched SQL insert files in `scripts/data_export/sql_batches/`.
"""

from __future__ import annotations

import csv
import json
import re
import secrets
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent
EXPORT_DIR = ROOT / "data_export"
BATCH_DIR = EXPORT_DIR / "sql_batches"
BATCH_DIR.mkdir(parents=True, exist_ok=True)

ROOMS = [
    ("ม.1/1", "m1_1"),
    ("ม.1/2", "m1_2"),
    ("ม.2/1", "m2_1"),
    ("ม.2/2", "m2_2"),
    ("ม.3/1", "m3_1"),
    ("ม.3/2", "m3_2"),
    ("ม.4/1", "m4_1"),
    ("ม.4/2", "m4_2"),
    ("ม.5/1", "m5_1"),
    ("ม.6/1", "m6_1"),
]

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def clean_spaces(val: str) -> str:
    return re.sub(r"\s+", " ", (val or "").strip())


def sql_str(val: str | None) -> str:
    if val is None:
        return "NULL"
    return "'" + str(val).replace("'", "''") + "'"


def read_csv_rows(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        return [
            {k.strip(): (v or "").strip() for k, v in row.items() if k is not None}
            for row in reader
            if any((v or "").strip() for v in row.values())
        ]


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    # 1. Load master students
    master_rows = read_csv_rows(EXPORT_DIR / "master_students.csv")
    students: dict[str, dict[str, str]] = {}
    for r in master_rows:
        code = clean_spaces(r.get("id", ""))
        if not code:
            continue
        students[code] = {
            "student_code": code,
            "full_name": clean_spaces(r.get("name", "")),
            "class_name": clean_spaces(r.get("class", "")),
        }

    master_count = len(students)
    att_raw = 0
    att_dedup: dict[tuple[str, str, str], dict[str, str]] = {}
    att_dups = 0
    beh_records: list[dict[str, object]] = []
    extra_students: list[str] = []

    activities = Counter()
    statuses = Counter()
    behaviors = Counter()
    classes = Counter()
    bad_dates_att = []
    bad_dates_beh = []

    for class_label, slug in ROOMS:
        # Room Students tab (check any missing from master)
        for r in read_csv_rows(EXPORT_DIR / f"{slug}_students.csv"):
            code = clean_spaces(r.get("id", ""))
            if code and code not in students:
                extra_students.append(code)
                students[code] = {
                    "student_code": code,
                    "full_name": clean_spaces(r.get("name", "")) or f"นักเรียน {code}",
                    "class_name": clean_spaces(r.get("class", "")) or class_label,
                }

        # Attendance tab
        for r in read_csv_rows(EXPORT_DIR / f"{slug}_attendance.csv"):
            att_raw += 1
            dt = clean_spaces(r.get("timestamp", ""))[:10]
            cls = clean_spaces(r.get("class", "")) or class_label
            act = clean_spaces(r.get("activity", "")) or "ไม่ระบุกิจกรรม"
            code = clean_spaces(r.get("studentId", ""))
            name = clean_spaces(r.get("studentName", ""))
            st = clean_spaces(r.get("status", ""))
            if not code or not dt:
                continue
            if not DATE_RE.match(dt):
                bad_dates_att.append((class_label, dt, code))
                continue
            if code not in students:
                extra_students.append(code)
                students[code] = {
                    "student_code": code,
                    "full_name": name or f"นักเรียน {code}",
                    "class_name": cls,
                }
            activities[act] += 1
            statuses[st] += 1
            key = (code, dt, act)
            if key in att_dedup:
                att_dups += 1
            att_dedup[key] = {
                "student_code": code,
                "record_date": dt,
                "class_name": cls,
                "activity": act,
                "status": st,
            }

        # Behavior tab
        for r in read_csv_rows(EXPORT_DIR / f"{slug}_behavior.csv"):
            dt = clean_spaces(r.get("วันที่", ""))[:10]
            cls = clean_spaces(r.get("ชั้นเรียน", "")) or class_label
            code = clean_spaces(r.get("เลขประจำตัว", ""))
            name = clean_spaces(r.get("ชื่อ-สกุล", ""))
            btext = clean_spaces(r.get("พฤติกรรม", ""))
            pts_raw = clean_spaces(r.get("คะแนน", "0"))
            if not code or not dt:
                continue
            if not DATE_RE.match(dt):
                bad_dates_beh.append((class_label, dt, code))
                continue
            if code not in students:
                extra_students.append(code)
                students[code] = {
                    "student_code": code,
                    "full_name": name or f"นักเรียน {code}",
                    "class_name": cls,
                }
            try:
                pts = int(float(pts_raw))
            except ValueError:
                pts = 0
            behaviors[(btext, pts)] += 1
            beh_records.append(
                {
                    "student_code": code,
                    "record_date": dt,
                    "class_name": cls,
                    "behavior_text": btext,
                    "points": pts,
                }
            )

    # Assign persistent random 4-digit PINs (reuse if pins_map.json exists)
    pins_path = EXPORT_DIR / "student_pins.json"
    existing_pins: dict[str, str] = {}
    if pins_path.exists():
        existing_pins = json.loads(pins_path.read_text(encoding="utf-8"))

    for code, s in students.items():
        classes[s["class_name"]] += 1
        pin = existing_pins.get(code)
        if not pin or not re.match(r"^\d{4}$", pin):
            # Avoid PIN equal to last 4 digits of student_code
            while True:
                pin = f"{secrets.randbelow(10000):04d}"
                if pin != code[-4:].zfill(4):
                    break
        s["verify_code"] = pin
        existing_pins[code] = pin

    pins_path.write_text(
        json.dumps(existing_pins, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    # Write clean SQL batches (clear previous batches first)
    for old in BATCH_DIR.glob("*.sql"):
        old.unlink()

    # Batch 00: Students
    stu_values = []
    for s in sorted(students.values(), key=lambda x: (x["class_name"], x["student_code"])):
        stu_values.append(
            f"({sql_str(s['student_code'])}, {sql_str(s['full_name'])}, "
            f"{sql_str(s['class_name'])}, {sql_str(s['verify_code'])}, true)"
        )
    stu_sql = (
        "INSERT INTO public.students (student_code, full_name, class_name, verify_code, is_active)\nVALUES\n"
        + ",\n".join(stu_values)
        + "\nON CONFLICT (student_code) DO UPDATE SET "
        "full_name = EXCLUDED.full_name, class_name = EXCLUDED.class_name;\n"
    )
    (BATCH_DIR / "00_students.sql").write_text(stu_sql, encoding="utf-8")

    # Batches 01..N: Attendance (chunks of 2000 rows each -> ~250KB per batch, well under 2MB)
    att_list = sorted(
        att_dedup.values(),
        key=lambda x: (x["record_date"], x["class_name"], x["student_code"], x["activity"]),
    )
    chunk_size = 2000
    att_batch_files = []
    for idx in range(0, len(att_list), chunk_size):
        chunk = att_list[idx : idx + chunk_size]
        vals = [
            f"({sql_str(a['student_code'])}, (SELECT id FROM public.academic_terms WHERE is_active = true LIMIT 1), "
            f"{sql_str(a['record_date'])}::date, {sql_str(a['class_name'])}, "
            f"{sql_str(a['activity'])}, {sql_str(a['status'])})"
            for a in chunk
        ]
        sql = (
            "INSERT INTO public.attendance_records "
            "(student_code, term_id, record_date, class_name, activity, status)\nVALUES\n"
            + ",\n".join(vals)
            + "\nON CONFLICT (student_code, record_date, activity) DO UPDATE SET "
            "status = EXCLUDED.status, class_name = EXCLUDED.class_name;\n"
        )
        fname = f"01_attendance_{idx // chunk_size + 1:02d}.sql"
        (BATCH_DIR / fname).write_text(sql, encoding="utf-8")
        att_batch_files.append(fname)

    # Batch 99: Behavior logs (chunks of 1000)
    beh_batch_files = []
    for idx in range(0, len(beh_records), 1000):
        chunk = beh_records[idx : idx + 1000]
        vals = [
            f"({sql_str(b['student_code'])}, (SELECT id FROM public.academic_terms WHERE is_active = true LIMIT 1), "
            f"{sql_str(b['record_date'])}::date, {sql_str(b['class_name'])}, "
            f"{sql_str(b['behavior_text'])}, {int(b['points'])})"
            for b in chunk
        ]
        sql = (
            "INSERT INTO public.behavior_logs "
            "(student_code, term_id, record_date, class_name, behavior_text, points)\nVALUES\n"
            + ",\n".join(vals)
            + ";\n"
        )
        fname = f"02_behavior_{idx // 1000 + 1:02d}.sql"
        (BATCH_DIR / fname).write_text(sql, encoding="utf-8")
        beh_batch_files.append(fname)

    summary = {
        "master_students": master_count,
        "extra_students_found_in_rooms": len(extra_students),
        "total_students_merged": len(students),
        "students_by_class": dict(sorted(classes.items())),
        "attendance_raw_rows": att_raw,
        "attendance_unique_rows": len(att_dedup),
        "attendance_duplicates_removed": att_dups,
        "attendance_batch_files": att_batch_files,
        "behavior_rows": len(beh_records),
        "behavior_batch_files": beh_batch_files,
        "activities": dict(activities),
        "statuses": dict(statuses),
        "behaviors_distinct": [
            {"text": t, "points": p, "count": c}
            for (t, p), c in behaviors.most_common(50)
        ],
        "bad_dates_att_count": len(bad_dates_att),
        "bad_dates_att_sample": bad_dates_att[:5],
        "bad_dates_beh_count": len(bad_dates_beh),
        "bad_dates_beh_sample": bad_dates_beh[:5],
    }

    (EXPORT_DIR / "audit_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
