"""Automated tests for FastAPI backend (in-memory fake Supabase client)."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import main  # noqa: E402
from auth import login_limiter, parent_pin_limiter  # noqa: E402
from security import hash_password  # noqa: E402


class FakeSupabase:
    def __init__(self) -> None:
        self.tables: dict[str, list[dict[str, Any]]] = {
            "academic_terms": [{"id": 1, "academic_year": 2569, "term": 1, "label": "ปีการศึกษา 2569", "is_active": True}],
            "users": [
                {
                    "id": 1,
                    "username": "admin",
                    "password_hash": hash_password("Admin@2569"),
                    "full_name": "ผู้ดูแลระบบ (Admin)",
                    "role": "admin",
                    "is_active": True,
                    "created_at": "2026-12-26T00:00:00Z",
                },
                {
                    "id": 2,
                    "username": "teacher",
                    "password_hash": hash_password("Teacher@2569"),
                    "full_name": "ครูผู้สอน (ทดสอบ)",
                    "role": "teacher",
                    "is_active": True,
                    "created_at": "2026-12-26T00:00:00Z",
                },
            ],
            "students": [
                {"student_code": "2940", "full_name": "เด็กชายทดสอบ หนึ่ง", "class_name": "ม.1/1", "verify_code": "4821", "is_active": True},
                {"student_code": "2941", "full_name": "เด็กหญิงทดสอบ สอง", "class_name": "ม.1/1", "verify_code": "7390", "is_active": True},
            ],
            "attendance_records": [
                {"id": 1, "student_code": "2940", "term_id": 1, "record_date": "2026-12-25", "class_name": "ม.1/1", "activity": "กิจกรรมหน้าเสาธง", "status": "เข้าร่วม"},
                {"id": 2, "student_code": "2940", "term_id": 1, "record_date": "2026-12-24", "class_name": "ม.1/1", "activity": "กิจกรรมหน้าเสาธง", "status": "ไม่เข้าร่วม"},
            ],
            "behavior_rules": [
                {"id": 1, "code": 1, "title": "แต่งกายไม่ถูกระเบียบ", "default_points": -3, "category": "การแต่งกาย", "is_active": True},
            ],
            "behavior_logs": [],
            "exam_settings": [
                {
                    "id": 1,
                    "term_id": 1,
                    "exam_title": "สอบปลายภาคเรียน ปีการศึกษา 2569",
                    "min_participation_percent": 60.0,
                    "start_date": None,
                    "end_date": None,
                    "activity_filter": None,
                }
            ],
            "exam_permissions": [],
        }
        self._next_id = 10

    def _match(self, row: dict[str, Any], filters: dict[str, str] | None) -> bool:
        if not filters:
            return True
        for k, v in filters.items():
            if v.startswith("eq."):
                target = v[3:]
                val = row.get(k)
                if isinstance(val, bool):
                    if str(val).lower() != target.lower():
                        return False
                elif str(val) != target:
                    return False
        return True

    async def select(self, table: str, *, select: str = "*", filters=None, order=None, limit=None):
        rows = [dict(r) for r in self.tables.get(table, []) if self._match(r, filters)]
        if table == "behavior_logs" and "students(full_name)" in select:
            smap = {s["student_code"]: s["full_name"] for s in self.tables["students"]}
            for r in rows:
                r["students"] = {"full_name": smap.get(r["student_code"], "")}
        elif select != "*":
            cols = {c.strip() for c in select.split(",") if "(" not in c}
            rows = [{k: v for k, v in r.items() if k in cols} for r in rows]
        if limit:
            rows = rows[:limit]
        return rows

    async def insert(self, table: str, payload, *, returning=True):
        items = payload if isinstance(payload, list) else [payload]
        out = []
        for item in items:
            row = dict(item)
            if "id" not in row and table != "students":
                self._next_id += 1
                row["id"] = self._next_id
            self.tables[table].append(row)
            out.append(dict(row))
        return out if returning else []

    async def upsert(self, table: str, payload, *, on_conflict: str, returning=False):
        keys = [k.strip() for k in on_conflict.split(",")]
        items = payload if isinstance(payload, list) else [payload]
        for item in items:
            matched = None
            for existing in self.tables[table]:
                if all(str(existing.get(k)) == str(item.get(k)) for k in keys):
                    matched = existing
                    break
            if matched:
                matched.update(item)
            else:
                row = dict(item)
                self._next_id += 1
                row["id"] = self._next_id
                self.tables[table].append(row)
        return []

    async def update(self, table: str, filters, payload, *, returning=True):
        updated = []
        for row in self.tables[table]:
            if self._match(row, filters):
                row.update(payload)
                updated.append(dict(row))
        return updated if returning else []

    async def delete(self, table: str, filters):
        self.tables[table] = [r for r in self.tables[table] if not self._match(r, filters)]

    async def rpc(self, fn_name: str, params=None):
        params = params or {}
        if fn_name == "get_dashboard_overview":
            return {
                "date": params.get("p_date", "2026-12-26"),
                "active_students": len(self.tables["students"]),
                "total_students": len(self.tables["students"]),
                "total_attendance": len(self.tables["attendance_records"]),
                "total_behaviors": len(self.tables["behavior_logs"]),
                "today_behaviors": 0,
                "today_attendance": 0,
                "today_present": 0,
                "today_absent": 0,
                "today_sick": 0,
                "today_personal": 0,
                "classes": [{"class_name": "ม.1/1", "student_count": len(self.tables["students"])}],
            }
        if fn_name == "get_class_stats":
            return [
                {
                    "student_code": s["student_code"],
                    "full_name": s["full_name"],
                    "class_name": s["class_name"],
                    "total_days": 2,
                    "present_count": 1,
                    "absent_count": 1,
                    "sick_count": 0,
                    "personal_count": 0,
                    "absent_percent": 50.0,
                    "behavior_count": 0,
                    "behavior_points": 0,
                }
                for s in self.tables["students"]
            ]
        if fn_name == "get_daily_report":
            return {
                "date": params.get("p_date"),
                "activity": params.get("p_activity") or "",
                "summary": {"total": 2, "present": 1, "absent": 1, "sick": 0, "personal": 0},
                "by_class": [{"class_name": "ม.1/1", "activity": "กิจกรรมหน้าเสาธง", "total": 2, "present": 1, "absent": 1, "sick": 0, "personal": 0}],
                "non_present_students": [],
                "behaviors": [],
            }
        if fn_name == "get_exam_eligibility_list":
            cfg = self.tables["exam_settings"][0]
            min_pct = float(cfg["min_participation_percent"])
            target_cls = params.get("p_class_name")
            target_code = params.get("p_student_code")
            out = []
            for s in self.tables["students"]:
                if not s.get("is_active", True):
                    continue
                if target_cls and s["class_name"] != target_cls:
                    continue
                if target_code and s["student_code"] != target_code:
                    continue
                atts = [a for a in self.tables["attendance_records"] if a["student_code"] == s["student_code"]]
                tot = len(atts)
                ab = sum(1 for a in atts if a["status"] == "ไม่เข้าร่วม")
                ab_pct = round((ab * 100.0) / tot, 2) if tot else 0.0
                part_pct = round(100.0 - ab_pct, 2) if tot else 100.0
                ep = next((e for e in self.tables["exam_permissions"] if e["student_code"] == s["student_code"]), None)
                checks = (ep or {}).get("checks") or {"hair": False, "shirt": False, "pants": False, "shoes": False, "belt": False, "nails": False}
                raw_status = (ep or {}).get("status", "pending")
                ov = bool((ep or {}).get("override_approved", False))
                elig = (part_pct >= min_pct) or ov
                all6 = all(bool(checks.get(k)) for k in ("hair", "shirt", "pants", "shoes", "belt", "nails"))
                eff = "ineligible" if not elig else ("denied" if raw_status == "denied" else ("permitted" if raw_status == "permitted" else "pending"))
                out.append({
                    "student_code": s["student_code"],
                    "full_name": s["full_name"],
                    "class_name": s["class_name"],
                    "total_days": tot,
                    "absent_count": ab,
                    "absent_percent": ab_pct,
                    "participation_percent": part_pct,
                    "min_participation_percent": min_pct,
                    "exam_title": cfg["exam_title"],
                    "checks": checks,
                    "raw_status": raw_status,
                    "override_approved": ov,
                    "override_reason": (ep or {}).get("override_reason"),
                    "override_approver_name": (ep or {}).get("override_approver_name"),
                    "override_at": (ep or {}).get("override_at"),
                    "approver_name": (ep or {}).get("approver_name"),
                    "approved_at": (ep or {}).get("approved_at"),
                    "note": (ep or {}).get("note"),
                    "is_activity_eligible": elig,
                    "all_6_passed": all6,
                    "effective_status": eff,
                })
            return out
        if fn_name == "get_behavior_timeline_v2":
            smap = {s["student_code"]: s["full_name"] for s in self.tables["students"]}
            cls = params.get("p_class_name")
            code = params.get("p_student_code")
            q = (params.get("p_search") or "").strip().lower()
            s_dt = params.get("p_start_date")
            e_dt = params.get("p_end_date")
            itype = params.get("p_item_type", "behavior")
            inc_res = bool(params.get("p_include_resolved", False))
            lim = int(params.get("p_limit", 50))
            off = int(params.get("p_offset", 0))

            beh_items = []
            for b in self.tables["behavior_logs"]:
                if cls and b["class_name"] != cls:
                    continue
                if code and b["student_code"] != code:
                    continue
                fname = smap.get(b["student_code"], "")
                if q and q not in b["student_code"].lower() and q not in fname.lower():
                    continue
                if s_dt and b["record_date"] < s_dt:
                    continue
                if e_dt and b["record_date"] > e_dt:
                    continue
                cleared = bool(b.get("is_cleared", False))
                if not inc_res and cleared:
                    continue
                beh_items.append({
                    "item_type": "behavior",
                    "record_id": b["id"],
                    "record_date": b["record_date"],
                    "created_at": b.get("created_at", "2026-12-26T00:00:00Z"),
                    "class_name": b["class_name"],
                    "student_code": b["student_code"],
                    "full_name": fname,
                    "title": b["behavior_text"],
                    "note": b.get("note"),
                    "points": b["points"],
                    "original_points": b.get("original_points", b["points"]),
                    "status": "แก้ไขแล้ว" if cleared else "พฤติกรรม",
                    "is_resolved": cleared,
                    "resolved_note": b.get("cleared_note"),
                    "resolved_at": b.get("cleared_at"),
                })

            abs_items = []
            for a in self.tables["attendance_records"]:
                if cls and a["class_name"] != cls:
                    continue
                if code and a["student_code"] != code:
                    continue
                fname = smap.get(a["student_code"], "")
                if q and q not in a["student_code"].lower() and q not in fname.lower():
                    continue
                if s_dt and a["record_date"] < s_dt:
                    continue
                if e_dt and a["record_date"] > e_dt:
                    continue
                if a["status"] != "ไม่เข้าร่วม" and not (inc_res and a["status"] == "ชดเชยแล้ว"):
                    continue
                abs_items.append({
                    "item_type": "absence",
                    "record_id": a["id"],
                    "record_date": a["record_date"],
                    "created_at": a.get("created_at", "2026-12-26T00:00:00Z"),
                    "class_name": a["class_name"],
                    "student_code": a["student_code"],
                    "full_name": fname,
                    "title": f"ไม่เข้าร่วม: {a['activity']}",
                    "note": None,
                    "points": 0,
                    "original_points": 0,
                    "status": a["status"],
                    "is_resolved": a["status"] == "ชดเชยแล้ว",
                    "resolved_note": a.get("remediated_note"),
                    "resolved_at": a.get("remediated_at"),
                })

            selected = (
                beh_items if itype == "behavior"
                else abs_items if itype == "absence"
                else beh_items + abs_items
            )
            selected.sort(key=lambda x: (x["record_date"], x["record_id"]), reverse=True)
            total = len(selected)
            return {
                "counts": {"behavior": len(beh_items), "absence": len(abs_items), "all": len(beh_items) + len(abs_items)},
                "total": total,
                "limit": lim,
                "offset": off,
                "has_more": (off + lim) < total,
                "items": selected[off : off + lim],
            }
        raise ValueError(fn_name)


def setup_client():
    fake = FakeSupabase()
    main.set_db_for_testing(fake)
    login_limiter._hits.clear()
    parent_pin_limiter._hits.clear()
    return TestClient(main.app), fake


def get_token(client: TestClient, username: str, password: str) -> str:
    res = client.post("/api/auth/login", json={"username": username, "password": password})
    assert res.status_code == 200, res.text
    return res.json()["token"]


def test_parent_report_requires_valid_pin():
    client, _ = setup_client()
    # Wrong PIN fails
    r_bad = client.post("/api/public/parent-report", json={"student_code": "2940", "verify_code": "0000"})
    assert r_bad.status_code == 401

    # Valid code + 4-digit PIN succeeds
    r_ok = client.post("/api/public/parent-report", json={"student_code": "2940", "verify_code": "4821"})
    assert r_ok.status_code == 200
    data = r_ok.json()
    assert data["student"]["student_code"] == "2940"
    assert "verify_code" not in data["student"]
    assert data["attendance_summary"]["total"] == 2
    assert data["attendance_summary"]["absent_percent"] == 50.0


def test_teacher_can_check_attendance_and_log_behavior_but_cannot_manage_users():
    client, fake = setup_client()
    token = get_token(client, "teacher", "Teacher@2569")
    headers = {"Authorization": f"Bearer {token}"}

    # Teacher cannot list users or create students
    assert client.get("/api/users", headers=headers).status_code == 403
    assert client.post(
        "/api/students",
        headers=headers,
        json={"student_code": "3000", "full_name": "เด็กชายใหม่ ทดสอบ", "class_name": "ม.1/1"},
    ).status_code == 403

    # Teacher lists students WITHOUT verify_code exposed
    r_stu = client.get("/api/students", headers=headers)
    assert r_stu.status_code == 200
    assert "verify_code" not in r_stu.json()["students"][0]

    # Teacher saves attendance twice on same day (upsert prevents duplicates)
    payload = {
        "record_date": "2026-12-26",
        "class_name": "ม.1/1",
        "activity": "กิจกรรมหน้าเสาธง",
        "records": [
            {"student_code": "2940", "status": "เข้าร่วม"},
            {"student_code": "2941", "status": "ลาป่วย"},
        ],
    }
    assert client.post("/api/attendance/bulk", headers=headers, json=payload).status_code == 200
    payload["records"][1]["status"] = "เข้าร่วม"
    assert client.post("/api/attendance/bulk", headers=headers, json=payload).status_code == 200
    day_rows = [r for r in fake.tables["attendance_records"] if r["record_date"] == "2026-12-26"]
    assert len(day_rows) == 2
    assert [r["status"] for r in day_rows if r["student_code"] == "2941"][0] == "เข้าร่วม"

    # Teacher logs behavior
    r_beh = client.post(
        "/api/behaviors",
        headers=headers,
        json={
            "student_code": "2940",
            "record_date": "2026-12-26",
            "rule_id": 1,
            "behavior_text": "แต่งกายไม่ถูกระเบียบ",
            "points": -3,
            "note": "ลืมเข็มขัด",
        },
    )
    assert r_beh.status_code == 200


def test_admin_can_manage_teachers_students_and_export_excel():
    client, _ = setup_client()
    token = get_token(client, "admin", "Admin@2569")
    headers = {"Authorization": f"Bearer {token}"}

    # Admin creates new teacher account
    r_user = client.post(
        "/api/users",
        headers=headers,
        json={
            "username": "kru_somchai",
            "full_name": "ครูสมชาย ใจดี",
            "role": "teacher",
            "password": "Password123",
        },
    )
    assert r_user.status_code == 201
    # New teacher can immediately log in
    new_token = get_token(client, "kru_somchai", "Password123")
    assert new_token

    # Admin creates new student (auto 4-digit PIN)
    r_stu = client.post(
        "/api/students",
        headers=headers,
        json={"student_code": "3100", "full_name": "เด็กชายใหม่ สุดยอด", "class_name": "ม.1/2"},
    )
    assert r_stu.status_code == 201
    pin = r_stu.json()["student"]["verify_code"]
    assert len(pin) == 4 and pin.isdigit()

    # Admin resets PIN
    r_pin = client.post("/api/students/3100/reset-pin", headers=headers)
    assert r_pin.status_code == 200
    assert len(r_pin.json()["student"]["verify_code"]) == 4

    # Admin exports Excel (stats, daily, pins, exam)
    for t in ("stats", "daily", "pins", "exam"):
        r_xl = client.get(f"/api/reports/export/excel?type={t}", headers=headers)
        assert r_xl.status_code == 200
        assert "spreadsheetml" in r_xl.headers["content-type"]
        assert len(r_xl.content) > 500


def test_exam_eligibility_60_percent_and_admin_override():
    client, _ = setup_client()
    teacher_h = {"Authorization": f"Bearer {get_token(client, 'teacher', 'Teacher@2569')}"}
    admin_h = {"Authorization": f"Bearer {get_token(client, 'admin', 'Admin@2569')}"}

    # Student 2940 has 1/2 absent (50% absent -> 50% participation < 60% -> ineligible!)
    r_pub = client.get("/api/public/exam-card/2940")
    assert r_pub.status_code == 200
    card = r_pub.json()["card"]
    assert card["participation_percent"] == 50.0
    assert card["is_activity_eligible"] is False
    assert card["effective_status"] == "ineligible"

    # Teacher CANNOT permit an ineligible student
    all_pass = {"hair": True, "shirt": True, "pants": True, "shoes": True, "belt": True, "nails": True}
    r_block = client.put(
        "/api/exam/permissions/2940",
        headers=teacher_h,
        json={"checks": all_pass, "status": "permitted"},
    )
    assert r_block.status_code == 400

    # Teacher CANNOT call admin override
    assert client.post(
        "/api/exam/permissions/2940/override",
        headers=teacher_h,
        json={"approve": True, "reason": "ชดเชยแล้ว"},
    ).status_code == 403

    # Admin override requires a non-empty reason
    assert client.post(
        "/api/exam/permissions/2940/override",
        headers=admin_h,
        json={"approve": True, "reason": ""},
    ).status_code == 400

    # Admin approves special override with reason
    r_ov = client.post(
        "/api/exam/permissions/2940/override",
        headers=admin_h,
        json={"approve": True, "reason": "ผ่านการทำกิจกรรมชดเชยครบแล้ว"},
    )
    assert r_ov.status_code == 200
    assert r_ov.json()["card"]["is_activity_eligible"] is True
    assert r_ov.json()["card"]["effective_status"] == "pending"

    # Now teacher CAN inspect 6 points and permit exam entry!
    r_ok = client.put(
        "/api/exam/permissions/2940",
        headers=teacher_h,
        json={"checks": all_pass, "status": "permitted", "note": "เรียบร้อยดี"},
    )
    assert r_ok.status_code == 200
    assert r_ok.json()["card"]["effective_status"] == "permitted"
    assert r_ok.json()["card"]["all_6_passed"] is True

    # Public QR exam card immediately reflects permitted status
    r_pub2 = client.get("/api/public/exam-card/2940")
    assert r_pub2.status_code == 200
    assert r_pub2.json()["card"]["effective_status"] == "permitted"


def test_behavior_timeline_and_admin_remediation_improves_eligibility():
    client, _ = setup_client()
    teacher_h = {"Authorization": f"Bearer {get_token(client, 'teacher', 'Teacher@2569')}"}
    admin_h = {"Authorization": f"Bearer {get_token(client, 'admin', 'Admin@2569')}"}

    # Log 1 behavior deduction for 2940
    r_b = client.post(
        "/api/behaviors",
        headers=teacher_h,
        json={
            "student_code": "2940",
            "record_date": "2026-12-25",
            "rule_id": 1,
            "behavior_text": "แต่งกายไม่ถูกระเบียบ",
            "points": -3,
        },
    )
    assert r_b.status_code == 200
    beh_id = r_b.json()["log"]["id"]

    # Unified timeline returns BOTH behavior and 'ไม่เข้าร่วม' (id=2) with counts & pagination
    r_tl = client.get("/api/behaviors/timeline?student_code=2940&item_type=all&limit=1&offset=0", headers=admin_h)
    assert r_tl.status_code == 200
    tl = r_tl.json()
    assert tl["counts"] == {"behavior": 1, "absence": 1, "all": 2}
    assert tl["total"] == 2
    assert tl["has_more"] is True
    assert len(tl["items"]) == 1

    r_tl_p2 = client.get("/api/behaviors/timeline?student_code=2940&item_type=all&limit=1&offset=1", headers=admin_h)
    assert r_tl_p2.status_code == 200
    assert r_tl_p2.json()["has_more"] is False
    types = {tl["items"][0]["item_type"], r_tl_p2.json()["items"][0]["item_type"]}
    assert types == {"behavior", "absence"}

    # Teacher CANNOT remediate absence or clear behavior
    assert client.post("/api/attendance/2/remediate", headers=teacher_h, json={"note": "ชดเชย"}).status_code == 403
    assert client.post(f"/api/behaviors/{beh_id}/clear", headers=teacher_h, json={"note": "แก้แล้ว"}).status_code == 403

    # Admin remediates absence id=2 -> status becomes 'ชดเชยแล้ว', participation jumps from 50% to 100%!
    r_rem = client.post("/api/attendance/2/remediate", headers=admin_h, json={"note": "บำเพ็ญประโยชน์ทำความสะอาด"})
    assert r_rem.status_code == 200
    card = client.get("/api/public/exam-card/2940").json()["card"]
    assert card["absent_percent"] == 0.0
    assert card["participation_percent"] == 100.0
    assert card["is_activity_eligible"] is True

    # Admin clears behavior deduction -> points becomes 0 while preserving original_points (-3)
    r_clr = client.post(f"/api/behaviors/{beh_id}/clear", headers=admin_h, json={"note": "บำเพ็ญประโยชน์ครบแล้ว"})
    assert r_clr.status_code == 200
    assert r_clr.json()["log"]["points"] == 0
    assert r_clr.json()["log"]["original_points"] == -3
    assert r_clr.json()["log"]["is_cleared"] is True
