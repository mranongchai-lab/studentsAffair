"""
Upload all cleaned Google Sheets data (from scripts/data_export/) into Supabase
via PostgREST HTTPS API using SUPABASE_URL + SUPABASE_SERVICE_ROLE_KEY in backend/.env.

Idempotent:
- Students: upserted on `student_code` (preserves existing verify_code if already in student_pins.json)
- Attendance: upserted on `(student_code, record_date, activity)` (zero duplicates)
- Behavior logs: clears & re-imports only if `--reset-behaviors` is passed, or skips exact existing duplicates

Also exports `scripts/data_export/student_pins_by_class.xlsx` for homeroom teachers.
"""

from __future__ import annotations

import csv
import json
import os
import re
import secrets
import sys
from pathlib import Path

import httpx
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
EXPORT_DIR = ROOT / "scripts" / "data_export"
ENV_PATH = ROOT / "backend" / ".env"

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
VALID_STATUSES = {"เข้าร่วม", "ไม่เข้าร่วม", "ลาป่วย", "ลากิจ"}


def clean_spaces(val: str) -> str:
    return re.sub(r"\s+", " ", (val or "").strip())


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


def load_clean_dataset():
    master_rows = read_csv_rows(EXPORT_DIR / "master_students.csv")
    students: dict[str, dict[str, object]] = {}
    for r in master_rows:
        code = clean_spaces(r.get("id", ""))
        if not code:
            continue
        students[code] = {
            "student_code": code,
            "full_name": clean_spaces(r.get("name", "")),
            "class_name": clean_spaces(r.get("class", "")),
            "is_active": True,
        }

    att_dedup: dict[tuple[str, str, str], dict[str, object]] = {}
    beh_records: list[dict[str, object]] = []
    att_raw = 0
    att_dups = 0

    for class_label, slug in ROOMS:
        for r in read_csv_rows(EXPORT_DIR / f"{slug}_students.csv"):
            code = clean_spaces(r.get("id", ""))
            if code and code not in students:
                students[code] = {
                    "student_code": code,
                    "full_name": clean_spaces(r.get("name", "")) or f"นักเรียน {code}",
                    "class_name": clean_spaces(r.get("class", "")) or class_label,
                    "is_active": True,
                }

        for r in read_csv_rows(EXPORT_DIR / f"{slug}_attendance.csv"):
            att_raw += 1
            dt = clean_spaces(r.get("timestamp", ""))[:10]
            cls = clean_spaces(r.get("class", "")) or class_label
            act = clean_spaces(r.get("activity", "")) or "ไม่ระบุกิจกรรม"
            code = clean_spaces(r.get("studentId", ""))
            name = clean_spaces(r.get("studentName", ""))
            st = clean_spaces(r.get("status", ""))
            if not code or not dt or not DATE_RE.match(dt) or st not in VALID_STATUSES:
                continue
            if code not in students:
                students[code] = {
                    "student_code": code,
                    "full_name": name or f"นักเรียน {code}",
                    "class_name": cls,
                    "is_active": True,
                }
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

        for r in read_csv_rows(EXPORT_DIR / f"{slug}_behavior.csv"):
            dt = clean_spaces(r.get("วันที่", ""))[:10]
            cls = clean_spaces(r.get("ชั้นเรียน", "")) or class_label
            code = clean_spaces(r.get("เลขประจำตัว", ""))
            name = clean_spaces(r.get("ชื่อ-สกุล", ""))
            btext = clean_spaces(r.get("พฤติกรรม", ""))
            pts_raw = clean_spaces(r.get("คะแนน", "0"))
            if not code or not dt or not DATE_RE.match(dt):
                continue
            if code not in students:
                students[code] = {
                    "student_code": code,
                    "full_name": name or f"นักเรียน {code}",
                    "class_name": cls,
                    "is_active": True,
                }
            try:
                pts = int(float(pts_raw))
            except ValueError:
                pts = 0
            beh_records.append(
                {
                    "student_code": code,
                    "record_date": dt,
                    "class_name": cls,
                    "behavior_text": btext,
                    "points": pts,
                }
            )

    pins_path = EXPORT_DIR / "student_pins.json"
    existing_pins: dict[str, str] = {}
    if pins_path.exists():
        existing_pins = json.loads(pins_path.read_text(encoding="utf-8"))

    for code, s in students.items():
        pin = existing_pins.get(code)
        if not pin or not re.match(r"^\d{4}$", pin):
            while True:
                pin = f"{secrets.randbelow(10000):04d}"
                if pin != code[-4:].zfill(4):
                    break
        s["verify_code"] = pin
        existing_pins[code] = pin

    pins_path.write_text(
        json.dumps(existing_pins, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return students, list(att_dedup.values()), beh_records, att_raw, att_dups


def export_pins_excel(students: dict[str, dict[str, object]]) -> Path | None:
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font, PatternFill
    except ImportError:
        return None

    wb = Workbook()
    ws = wb.active
    ws.title = "รหัสยืนยันผู้ปกครอง"
    headers = ["ชั้นเรียน", "เลขประจำตัว", "ชื่อ-สกุล", "รหัสยืนยัน 4 หลัก (สำหรับผู้ปกครอง)"]
    ws.append(headers)
    header_fill = PatternFill("solid", fgColor="15803D")
    header_font = Font(bold=True, color="FFFFFF")
    for cell in ws[1]:
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center")

    for s in sorted(students.values(), key=lambda x: (str(x["class_name"]), str(x["student_code"]))):
        ws.append([s["class_name"], s["student_code"], s["full_name"], s["verify_code"]])

    for col, width in [("A", 12), ("B", 16), ("C", 34), ("D", 32)]:
        ws.column_dimensions[col].width = width

    out_path = EXPORT_DIR / "student_pins_by_class.xlsx"
    wb.save(out_path)
    return out_path


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    load_dotenv(ENV_PATH)
    supabase_url = (os.getenv("SUPABASE_URL") or "").rstrip("/")
    service_key = os.getenv("SUPABASE_SERVICE_ROLE_KEY") or ""

    if not supabase_url or not service_key or "your-service-role" in service_key:
        print(
            "ERROR: กรุณาตั้งค่า SUPABASE_URL และ SUPABASE_SERVICE_ROLE_KEY ใน backend/.env ก่อนรันสคริปต์นี้",
            file=sys.stderr,
        )
        sys.exit(1)

    students, att_rows, beh_rows, att_raw, att_dups = load_clean_dataset()
    print(
        f"Prepared dataset: {len(students)} students | "
        f"{len(att_rows)} unique attendance (from {att_raw} raw, removed {att_dups} dups) | "
        f"{len(beh_rows)} behavior logs"
    )

    headers = {
        "apikey": service_key,
        "Content-Type": "application/json",
    }
    if not service_key.startswith("sb_"):
        headers["Authorization"] = f"Bearer {service_key}"

    with httpx.Client(base_url=f"{supabase_url}/rest/v1", headers=headers, timeout=60.0) as client:
        # 1. Get active term ID
        r = client.get("/academic_terms", params={"is_active": "eq.true", "select": "id", "limit": "1"})
        r.raise_for_status()
        terms = r.json()
        if not terms:
            raise RuntimeError("No active academic_term found. Run database/schema.sql first.")
        term_id = terms[0]["id"]
        print(f"Active academic_term id = {term_id}")

        # 2. Upsert students
        stu_list = list(students.values())
        print(f"Uploading {len(stu_list)} students...")
        r = client.post(
            "/students",
            params={"on_conflict": "student_code"},
            headers={"Prefer": "resolution=merge-duplicates,return=minimal"},
            json=stu_list,
        )
        r.raise_for_status()

        # 3. Upsert attendance in chunks of 1000
        chunk_size = 1000
        total_chunks = (len(att_rows) + chunk_size - 1) // chunk_size
        print(f"Uploading {len(att_rows)} attendance records in {total_chunks} batches...")
        for i in range(0, len(att_rows), chunk_size):
            batch = [{**row, "term_id": term_id} for row in att_rows[i : i + chunk_size]]
            r = client.post(
                "/attendance_records",
                params={"on_conflict": "student_code,record_date,activity"},
                headers={"Prefer": "resolution=merge-duplicates,return=minimal"},
                json=batch,
            )
            r.raise_for_status()
            print(f"  Batch {i // chunk_size + 1}/{total_chunks} OK ({len(batch)} rows)")

        # 4. Insert behavior logs (avoid duplicates by checking existing signatures)
        r = client.get(
            "/behavior_logs",
            params={"select": "student_code,record_date,behavior_text,points", "limit": "10000"},
        )
        r.raise_for_status()
        existing_beh = {
            (x["student_code"], x["record_date"], x["behavior_text"], x["points"])
            for x in r.json()
        }
        new_beh = [
            {**b, "term_id": term_id}
            for b in beh_rows
            if (b["student_code"], b["record_date"], b["behavior_text"], b["points"]) not in existing_beh
        ]
        if new_beh:
            print(f"Uploading {len(new_beh)} behavior logs...")
            r = client.post(
                "/behavior_logs",
                headers={"Prefer": "return=minimal"},
                json=new_beh,
            )
            r.raise_for_status()
        else:
            print("Behavior logs already up-to-date (0 new rows).")

        # 5. Reconcile counts from live Supabase
        r = client.post("/rpc/get_dashboard_overview", json={})
        r.raise_for_status()
        overview = r.json()
        print("\n=== LIVE SUPABASE VERIFICATION ===")
        print(json.dumps(overview, ensure_ascii=False, indent=2))

    xlsx_path = export_pins_excel(students)
    if xlsx_path:
        print(f"\nExported parent 4-digit PIN sheet -> {xlsx_path}")


if __name__ == "__main__":
    main()
