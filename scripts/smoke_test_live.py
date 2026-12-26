"""Read-only live smoke test against real Supabase PostgreSQL via FastAPI TestClient."""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from fastapi.testclient import TestClient  # noqa: E402
import main  # noqa: E402


def main_check() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    pins_path = ROOT / "scripts" / "data_export" / "student_pins.json"
    pins = json.loads(pins_path.read_text(encoding="utf-8"))
    pin_2940 = pins["2940"]

    with TestClient(main.app) as client:
        t0 = time.perf_counter()
        r = client.get("/api/health")
        assert r.status_code == 200 and r.json()["database"] == "connected", r.text
        print(f"1. /api/health: OK ({(time.perf_counter()-t0)*1000:.0f} ms) -> {r.json()}")

        t0 = time.perf_counter()
        r = client.post("/api/auth/login", json={"username": "admin", "password": "Admin@2569"})
        assert r.status_code == 200, r.text
        admin_tok = r.json()["token"]
        print(f"2. /api/auth/login (admin): OK ({(time.perf_counter()-t0)*1000:.0f} ms)")

        t0 = time.perf_counter()
        r_t = client.post("/api/auth/login", json={"username": "teacher", "password": "Teacher@2569"})
        assert r_t.status_code == 200, r_t.text
        print(f"3. /api/auth/login (teacher): OK ({(time.perf_counter()-t0)*1000:.0f} ms)")

        h = {"Authorization": f"Bearer {admin_tok}"}

        t0 = time.perf_counter()
        r = client.get("/api/dashboard?date=2026-12-25", headers=h)
        assert r.status_code == 200, r.text
        d = r.json()
        print(
            f"4. /api/dashboard: OK ({(time.perf_counter()-t0)*1000:.0f} ms) -> "
            f"students={d['active_students']}, att={d['total_attendance']}, beh={d['total_behaviors']}"
        )

        t0 = time.perf_counter()
        r = client.get("/api/reports/stats?class_name=ม.1/1", headers=h)
        assert r.status_code == 200 and len(r.json()["rows"]) == 16, r.text
        print(f"5. /api/reports/stats (ม.1/1): OK ({(time.perf_counter()-t0)*1000:.0f} ms) -> {len(r.json()['rows'])} students")

        t0 = time.perf_counter()
        r = client.get("/api/reports/daily?date=2026-12-25", headers=h)
        assert r.status_code == 200, r.text
        print(f"6. /api/reports/daily (2026-12-25): OK ({(time.perf_counter()-t0)*1000:.0f} ms) -> total={r.json()['summary']['total']}")

        r_bad = client.post("/api/public/parent-report", json={"student_code": "2940", "verify_code": "0000"})
        assert r_bad.status_code == 401, r_bad.text
        t0 = time.perf_counter()
        r_ok = client.post("/api/public/parent-report", json={"student_code": "2940", "verify_code": pin_2940})
        assert r_ok.status_code == 200, r_ok.text
        p = r_ok.json()
        print(
            f"7. /api/public/parent-report (2940 + PIN): OK ({(time.perf_counter()-t0)*1000:.0f} ms) -> "
            f"att_total={p['attendance_summary']['total']}, absent_pct={p['attendance_summary']['absent_percent']}%"
        )

        t0 = time.perf_counter()
        r_xl = client.get("/api/reports/export/excel?type=stats&class_name=ม.1/1", headers=h)
        assert r_xl.status_code == 200 and len(r_xl.content) > 2000
        print(f"8. /api/reports/export/excel (stats): OK ({(time.perf_counter()-t0)*1000:.0f} ms) -> {len(r_xl.content)} bytes")

        t0 = time.perf_counter()
        r_ex = client.get("/api/exam/permissions", headers=h)
        assert r_ex.status_code == 200, r_ex.text
        ex_sum = r_ex.json()["summary"]
        print(
            f"9. /api/exam/permissions: OK ({(time.perf_counter()-t0)*1000:.0f} ms) -> "
            f"total={ex_sum['total']}, pending={ex_sum['pending']}, ineligible(<60%)={ex_sum['ineligible']}"
        )

        t0 = time.perf_counter()
        r_card = client.get("/api/public/exam-card/2940")
        assert r_card.status_code == 200, r_card.text
        c = r_card.json()["card"]
        print(
            f"10. /api/public/exam-card/2940: OK ({(time.perf_counter()-t0)*1000:.0f} ms) -> "
            f"participation={c['participation_percent']}%, status={c['effective_status']}"
        )

        t0 = time.perf_counter()
        r_ex_xl = client.get("/api/reports/export/excel?type=exam&class_name=ม.1/1", headers=h)
        assert r_ex_xl.status_code == 200 and len(r_ex_xl.content) > 2000
        print(f"11. /api/reports/export/excel (exam): OK ({(time.perf_counter()-t0)*1000:.0f} ms) -> {len(r_ex_xl.content)} bytes")

        t0 = time.perf_counter()
        r_tl = client.get("/api/behaviors/timeline?item_type=behavior&limit=50&offset=0", headers=h)
        assert r_tl.status_code == 200 and len(r_tl.json()["items"]) == 50, r_tl.text
        tl = r_tl.json()
        print(
            f"12. /api/behaviors/timeline (behavior, p1): OK ({(time.perf_counter()-t0)*1000:.0f} ms) -> "
            f"counts={tl['counts']}, has_more={tl['has_more']}"
        )

        t0 = time.perf_counter()
        r_tl_stu = client.get("/api/behaviors/timeline?search=2940&item_type=all&limit=50&offset=0", headers=h)
        assert r_tl_stu.status_code == 200, r_tl_stu.text
        tl2 = r_tl_stu.json()
        print(
            f"13. /api/behaviors/timeline (search=2940): OK ({(time.perf_counter()-t0)*1000:.0f} ms) -> "
            f"{len(tl2['items'])}/{tl2['total']} items"
        )

    print("ALL_LIVE_CHECKS_PASSED")


if __name__ == "__main__":
    main_check()
