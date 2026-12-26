"""
FastAPI Backend for ระบบงานกิจการนักเรียน โรงเรียนเทพอุดมวิทยา
Deployable directly to Railway.app and connected to Supabase PostgreSQL.
"""

from __future__ import annotations

import io
import re
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta, timezone
from typing import Any, Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from pydantic import BaseModel, Field, field_validator

from auth import (
    client_ip,
    create_access_token,
    get_current_user,
    login_limiter,
    parent_pin_limiter,
    require_admin,
)
from config import get_settings
from security import generate_verify_code, hash_password, verify_password
from supabase_client import SupabaseClient

BANGKOK_TZ = timezone(timedelta(hours=7))
VALID_STATUSES = ("เข้าร่วม", "ไม่เข้าร่วม", "ลาป่วย", "ลากิจ")
PIN_RE = re.compile(r"^[0-9]{4}$")
USERNAME_RE = re.compile(r"^[a-z0-9_.-]{3,32}$")

_db: SupabaseClient | None = None


def get_db() -> SupabaseClient:
    if _db is None:
        settings = get_settings()
        if not settings.is_supabase_configured:
            raise HTTPException(
                status_code=503,
                detail="ยังไม่ได้ตั้งค่า SUPABASE_URL หรือ SUPABASE_SERVICE_ROLE_KEY บนเซิร์ฟเวอร์",
            )
        raise HTTPException(status_code=503, detail="Database client is not initialized")
    return _db


def set_db_for_testing(client: Any) -> None:
    global _db
    _db = client


@asynccontextmanager
async def lifespan(_app: FastAPI):
    global _db
    settings = get_settings()
    if settings.is_supabase_configured and _db is None:
        _db = SupabaseClient(settings.supabase_url, settings.supabase_service_role_key)
    try:
        yield
    finally:
        if _db is not None and isinstance(_db, SupabaseClient):
            await _db.close()
            _db = None


app = FastAPI(
    title="ระบบงานกิจการนักเรียน โรงเรียนเทพอุดมวิทยา API",
    version="2.0.0",
    lifespan=lifespan,
)

settings = get_settings()
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins if settings.allowed_origins else ["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


def today_bkk() -> str:
    return datetime.now(BANGKOK_TZ).date().isoformat()


def clean_text(val: str) -> str:
    return re.sub(r"\s+", " ", val.strip())


async def get_active_term_id(db: SupabaseClient) -> int:
    rows = await db.select(
        "academic_terms",
        select="id",
        filters={"is_active": "eq.true"},
        limit=1,
    )
    if not rows:
        raise HTTPException(status_code=500, detail="ไม่พบปีการศึกษาที่เปิดใช้งานในฐานข้อมูล")
    return int(rows[0]["id"])


# ============================================================================
# Pydantic Schemas
# ============================================================================

class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=50)
    password: str = Field(min_length=1, max_length=128)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1)
    new_password: str = Field(min_length=6, max_length=128)


class ParentReportRequest(BaseModel):
    student_code: str = Field(min_length=1, max_length=30)
    verify_code: str = Field(min_length=4, max_length=4)

    @field_validator("verify_code")
    @classmethod
    def check_pin(cls, v: str) -> str:
        v = v.strip()
        if not PIN_RE.match(v):
            raise ValueError("รหัสยืนยันต้องเป็นตัวเลข 4 หลัก")
        return v


class AttendanceItem(BaseModel):
    student_code: str = Field(min_length=1, max_length=30)
    status: Literal["เข้าร่วม", "ไม่เข้าร่วม", "ลาป่วย", "ลากิจ"]


class AttendanceBulkRequest(BaseModel):
    record_date: date
    class_name: str = Field(min_length=1, max_length=30)
    activity: str = Field(min_length=1, max_length=100)
    records: list[AttendanceItem] = Field(min_length=1)


class BehaviorCreateRequest(BaseModel):
    student_code: str = Field(min_length=1, max_length=30)
    record_date: date
    rule_id: int | None = None
    behavior_text: str = Field(min_length=1, max_length=300)
    points: int = Field(ge=-100, le=100)
    note: str | None = Field(default=None, max_length=300)


class StudentCreateRequest(BaseModel):
    student_code: str = Field(min_length=1, max_length=30)
    full_name: str = Field(min_length=2, max_length=150)
    class_name: str = Field(min_length=1, max_length=30)
    verify_code: str | None = Field(default=None, max_length=4)

    @field_validator("verify_code")
    @classmethod
    def check_optional_pin(cls, v: str | None) -> str | None:
        if v is None or v.strip() == "":
            return None
        v = v.strip()
        if not PIN_RE.match(v):
            raise ValueError("รหัสยืนยันต้องเป็นตัวเลข 4 หลัก")
        return v


class StudentUpdateRequest(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=150)
    class_name: str | None = Field(default=None, min_length=1, max_length=30)
    verify_code: str | None = Field(default=None, max_length=4)
    is_active: bool | None = None

    @field_validator("verify_code")
    @classmethod
    def check_optional_pin(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = v.strip()
        if not PIN_RE.match(v):
            raise ValueError("รหัสยืนยันต้องเป็นตัวเลข 4 หลัก")
        return v


class UserCreateRequest(BaseModel):
    username: str = Field(min_length=3, max_length=32)
    full_name: str = Field(min_length=2, max_length=120)
    role: Literal["admin", "teacher"] = "teacher"
    password: str = Field(min_length=6, max_length=128)

    @field_validator("username")
    @classmethod
    def normalize_username(cls, v: str) -> str:
        v = v.strip().lower()
        if not USERNAME_RE.match(v):
            raise ValueError("ชื่อผู้ใช้ต้องเป็นภาษาอังกฤษพิมพ์เล็ก ตัวเลข หรือ _.- ความยาว 3-32 ตัวอักษร")
        return v


class UserUpdateRequest(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=120)
    role: Literal["admin", "teacher"] | None = None
    is_active: bool | None = None
    new_password: str | None = Field(default=None, min_length=6, max_length=128)


class ExamChecksModel(BaseModel):
    hair: bool = False
    shirt: bool = False
    pants: bool = False
    shoes: bool = False
    belt: bool = False
    nails: bool = False


class ExamInspectionRequest(BaseModel):
    checks: ExamChecksModel
    status: Literal["pending", "permitted", "denied"] = "pending"
    note: str | None = Field(default=None, max_length=300)


class ExamOverrideRequest(BaseModel):
    approve: bool = True
    reason: str | None = Field(default=None, max_length=300)


class ExamSettingsUpdateRequest(BaseModel):
    exam_title: str | None = Field(default=None, min_length=2, max_length=200)
    min_participation_percent: float | None = Field(default=None, ge=0, le=100)
    start_date: date | None = None
    end_date: date | None = None
    activity_filter: str | None = None
    clear_dates: bool = False


class RemediateNoteRequest(BaseModel):
    note: str | None = Field(default=None, max_length=300)


# ============================================================================
# 1. Health & Keep-Alive
# ============================================================================

@app.get("/api/health")
async def health_check():
    cfg = get_settings()
    if not cfg.is_supabase_configured or _db is None:
        return {"status": "ok", "database": "not_configured", "time": today_bkk()}
    try:
        await _db.select("academic_terms", select="id", limit=1)
        return {"status": "ok", "database": "connected", "time": today_bkk()}
    except Exception as exc:
        return {"status": "degraded", "database": str(exc), "time": today_bkk()}


# ============================================================================
# 2. Authentication (Teacher / Admin)
# ============================================================================

@app.post("/api/auth/login")
async def login(body: LoginRequest, request: Request, db: SupabaseClient = Depends(get_db)):
    uname = body.username.strip().lower()
    rate_key = f"{client_ip(request)}:{uname}"
    login_limiter.check(rate_key)

    users = await db.select(
        "users",
        select="id,username,password_hash,full_name,role,is_active",
        filters={"username": f"eq.{uname}"},
        limit=1,
    )
    if not users:
        raise HTTPException(status_code=401, detail="ชื่อผู้ใช้หรือรหัสผ่านไม่ถูกต้อง")

    user = users[0]
    if not user.get("is_active"):
        raise HTTPException(status_code=403, detail="บัญชีนี้ถูกระงับการใช้งาน กรุณาติดต่อผู้ดูแลระบบ")

    if not verify_password(body.password, user["password_hash"]):
        raise HTTPException(status_code=401, detail="ชื่อผู้ใช้หรือรหัสผ่านไม่ถูกต้อง")

    login_limiter.reset(rate_key)
    token = create_access_token(user)
    return {
        "token": token,
        "user": {
            "id": user["id"],
            "username": user["username"],
            "full_name": user["full_name"],
            "role": user["role"],
        },
    }


@app.get("/api/auth/me")
async def auth_me(current_user: dict[str, Any] = Depends(get_current_user)):
    return {"user": current_user}


@app.post("/api/auth/change-password")
async def change_password(
    body: ChangePasswordRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
    db: SupabaseClient = Depends(get_db),
):
    rows = await db.select(
        "users",
        select="id,password_hash",
        filters={"id": f"eq.{current_user['id']}"},
        limit=1,
    )
    if not rows or not verify_password(body.current_password, rows[0]["password_hash"]):
        raise HTTPException(status_code=400, detail="รหัสผ่านปัจจุบันไม่ถูกต้อง")

    await db.update(
        "users",
        filters={"id": f"eq.{current_user['id']}"},
        payload={"password_hash": hash_password(body.new_password)},
        returning=False,
    )
    return {"message": "เปลี่ยนรหัสผ่านเรียบร้อยแล้ว"}


# ============================================================================
# 3. Public Parent / Student Lookup (Student Code + 4-Digit PIN)
# ============================================================================

@app.post("/api/public/parent-report")
async def parent_report(
    body: ParentReportRequest,
    request: Request,
    db: SupabaseClient = Depends(get_db),
):
    code = body.student_code.strip()
    rate_key = f"{client_ip(request)}:{code}"
    parent_pin_limiter.check(rate_key)

    students = await db.select(
        "students",
        select="student_code,full_name,class_name,verify_code,is_active",
        filters={"student_code": f"eq.{code}"},
        limit=1,
    )
    if (
        not students
        or not students[0].get("is_active")
        or students[0].get("verify_code") != body.verify_code.strip()
    ):
        raise HTTPException(
            status_code=401,
            detail="เลขประจำตัวนักเรียนหรือรหัสยืนยัน 4 หลักไม่ถูกต้อง",
        )

    parent_pin_limiter.reset(rate_key)
    stu = students[0]

    att_rows = await db.select(
        "attendance_records",
        select="record_date,activity,status",
        filters={"student_code": f"eq.{code}"},
        order="record_date.desc,id.desc",
        limit=1000,
    )
    beh_rows = await db.select(
        "behavior_logs",
        select="record_date,behavior_text,points,note",
        filters={"student_code": f"eq.{code}"},
        order="record_date.desc,id.desc",
        limit=500,
    )

    total = len(att_rows)
    present = sum(1 for r in att_rows if r["status"] in ("เข้าร่วม", "ชดเชยแล้ว"))
    absent = sum(1 for r in att_rows if r["status"] == "ไม่เข้าร่วม")
    sick = sum(1 for r in att_rows if r["status"] == "ลาป่วย")
    personal = sum(1 for r in att_rows if r["status"] == "ลากิจ")
    absent_pct = round((absent * 100.0) / total, 2) if total > 0 else 0.0
    participation_pct = round(100.0 - absent_pct, 2) if total > 0 else 100.0
    behavior_points = sum(int(b["points"]) for b in beh_rows)

    exam_rows = await db.rpc("get_exam_eligibility_list", {"p_student_code": code})
    exam_info = exam_rows[0] if exam_rows else None

    return {
        "student": {
            "student_code": stu["student_code"],
            "full_name": stu["full_name"],
            "class_name": stu["class_name"],
        },
        "attendance_summary": {
            "total": total,
            "present": present,
            "absent": absent,
            "sick": sick,
            "personal": personal,
            "absent_percent": absent_pct,
            "participation_percent": participation_pct,
        },
        "behavior_summary": {
            "count": len(beh_rows),
            "total_points": behavior_points,
        },
        "exam": exam_info,
        "attendance_history": att_rows,
        "behavior_history": beh_rows,
    }


@app.get("/api/public/exam-card/{student_code}")
async def public_exam_card(
    student_code: str,
    db: SupabaseClient = Depends(get_db),
):
    """Public QR exam card lookup for fast inspection at exam room entrance."""
    code = student_code.strip()
    rows = await db.rpc("get_exam_eligibility_list", {"p_student_code": code})
    if not rows:
        raise HTTPException(status_code=404, detail="ไม่พบข้อมูลบัตรเข้าห้องสอบของรหัสนักเรียนนี้")
    return {"card": rows[0]}


# ============================================================================
# 4. Dashboard & Reference Data (Authenticated Staff)
# ============================================================================

@app.get("/api/dashboard")
async def dashboard_overview(
    target_date: str | None = Query(default=None, alias="date"),
    _user: dict[str, Any] = Depends(get_current_user),
    db: SupabaseClient = Depends(get_db),
):
    dt = target_date or today_bkk()
    overview = await db.rpc("get_dashboard_overview", {"p_date": dt})
    return overview


@app.get("/api/behavior-rules")
async def list_behavior_rules(
    _user: dict[str, Any] = Depends(get_current_user),
    db: SupabaseClient = Depends(get_db),
):
    rows = await db.select(
        "behavior_rules",
        select="id,code,title,default_points,category",
        filters={"is_active": "eq.true"},
        order="code.asc,id.asc",
    )
    return {"rules": rows}


# ============================================================================
# 5. Attendance (Check-in & Bulk Save)
# ============================================================================

@app.get("/api/attendance")
async def get_attendance_sheet(
    class_name: str = Query(..., min_length=1),
    record_date: str = Query(..., alias="date"),
    activity: str = Query(default="กิจกรรมหน้าเสาธง"),
    _user: dict[str, Any] = Depends(get_current_user),
    db: SupabaseClient = Depends(get_db),
):
    students = await db.select(
        "students",
        select="student_code,full_name,class_name",
        filters={"class_name": f"eq.{class_name}", "is_active": "eq.true"},
        order="student_code.asc",
    )
    existing = await db.select(
        "attendance_records",
        select="student_code,status",
        filters={
            "class_name": f"eq.{class_name}",
            "record_date": f"eq.{record_date}",
            "activity": f"eq.{activity}",
        },
    )
    existing_map = {r["student_code"]: r["status"] for r in existing}
    rows = [
        {
            "student_code": s["student_code"],
            "full_name": s["full_name"],
            "class_name": s["class_name"],
            "status": existing_map.get(s["student_code"], "เข้าร่วม"),
            "already_recorded": s["student_code"] in existing_map,
        }
        for s in students
    ]
    return {
        "class_name": class_name,
        "date": record_date,
        "activity": activity,
        "has_existing": len(existing_map) > 0,
        "students": rows,
    }


@app.post("/api/attendance/bulk")
async def save_attendance_bulk(
    body: AttendanceBulkRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
    db: SupabaseClient = Depends(get_db),
):
    term_id = await get_active_term_id(db)
    act = clean_text(body.activity)
    cls = clean_text(body.class_name)
    dt_str = body.record_date.isoformat()

    payload = [
        {
            "student_code": r.student_code.strip(),
            "term_id": term_id,
            "record_date": dt_str,
            "class_name": cls,
            "activity": act,
            "status": r.status,
            "recorded_by": current_user["id"],
        }
        for r in body.records
    ]
    await db.upsert(
        "attendance_records",
        payload,
        on_conflict="student_code,record_date,activity",
        returning=False,
    )
    return {"message": f"บันทึกการเช็คชื่อห้อง {cls} จำนวน {len(payload)} คนเรียบร้อยแล้ว", "saved": len(payload)}


# ============================================================================
# 6. Behavior Logging
# ============================================================================

@app.get("/api/behaviors")
async def list_behaviors(
    class_name: str | None = Query(default=None),
    student_code: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    _user: dict[str, Any] = Depends(get_current_user),
    db: SupabaseClient = Depends(get_db),
):
    filters: dict[str, str] = {}
    if class_name:
        filters["class_name"] = f"eq.{class_name}"
    if student_code:
        filters["student_code"] = f"eq.{student_code}"

    logs = await db.select(
        "behavior_logs",
        select="id,student_code,record_date,class_name,rule_id,behavior_text,points,note,created_at,students(full_name)",
        filters=filters,
        order="record_date.desc,id.desc",
        limit=limit,
    )
    formatted = [
        {
            "id": x["id"],
            "student_code": x["student_code"],
            "full_name": (x.get("students") or {}).get("full_name", ""),
            "class_name": x["class_name"],
            "record_date": x["record_date"],
            "rule_id": x["rule_id"],
            "behavior_text": x["behavior_text"],
            "points": x["points"],
            "note": x.get("note") or "",
        }
        for x in logs
    ]
    return {"logs": formatted}


@app.post("/api/behaviors")
async def create_behavior(
    body: BehaviorCreateRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
    db: SupabaseClient = Depends(get_db),
):
    code = body.student_code.strip()
    stu_rows = await db.select(
        "students",
        select="student_code,full_name,class_name",
        filters={"student_code": f"eq.{code}", "is_active": "eq.true"},
        limit=1,
    )
    if not stu_rows:
        raise HTTPException(status_code=404, detail="ไม่พบข้อมูลนักเรียนรหัสนี้ในระบบ")

    term_id = await get_active_term_id(db)
    stu = stu_rows[0]
    created = await db.insert(
        "behavior_logs",
        {
            "student_code": code,
            "term_id": term_id,
            "record_date": body.record_date.isoformat(),
            "class_name": stu["class_name"],
            "rule_id": body.rule_id,
            "behavior_text": clean_text(body.behavior_text),
            "points": body.points,
            "note": clean_text(body.note) if body.note else None,
            "recorded_by": current_user["id"],
        },
        returning=True,
    )
    return {"message": f"บันทึกพฤติกรรมของ {stu['full_name']} เรียบร้อยแล้ว", "log": created[0]}


@app.delete("/api/behaviors/{log_id}")
async def delete_behavior(
    log_id: int,
    _admin: dict[str, Any] = Depends(require_admin),
    db: SupabaseClient = Depends(get_db),
):
    await db.delete("behavior_logs", {"id": f"eq.{log_id}"})
    return {"message": "ลบรายการพฤติกรรมเรียบร้อยแล้ว"}


@app.get("/api/behaviors/timeline")
async def behavior_timeline(
    class_name: str | None = Query(default=None),
    student_code: str | None = Query(default=None),
    search: str | None = Query(default=None),
    start_date: str | None = Query(default=None),
    end_date: str | None = Query(default=None),
    item_type: Literal["all", "behavior", "absence"] = Query(default="behavior"),
    include_resolved: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _user: dict[str, Any] = Depends(get_current_user),
    db: SupabaseClient = Depends(get_db),
):
    data = await db.rpc(
        "get_behavior_timeline_v2",
        {
            "p_class_name": class_name or None,
            "p_student_code": student_code or None,
            "p_search": search or None,
            "p_start_date": start_date or None,
            "p_end_date": end_date or None,
            "p_item_type": item_type,
            "p_include_resolved": include_resolved,
            "p_limit": limit,
            "p_offset": offset,
        },
    )
    return data


@app.post("/api/behaviors/{log_id}/clear")
async def clear_behavior_log(
    log_id: int,
    body: RemediateNoteRequest,
    admin_user: dict[str, Any] = Depends(require_admin),
    db: SupabaseClient = Depends(get_db),
):
    rows = await db.select(
        "behavior_logs",
        select="id,points,original_points,is_cleared",
        filters={"id": f"eq.{log_id}"},
        limit=1,
    )
    if not rows:
        raise HTTPException(status_code=404, detail="ไม่พบรายการพฤติกรรมนี้")
    cur = rows[0]
    orig = cur["original_points"] if cur.get("original_points") is not None else cur["points"]
    note_txt = clean_text(body.note) if body.note and body.note.strip() else "บำเพ็ญประโยชน์แก้ไขพฤติกรรมแล้ว"
    now_iso = datetime.now(timezone.utc).isoformat()
    updated = await db.update(
        "behavior_logs",
        filters={"id": f"eq.{log_id}"},
        payload={
            "original_points": orig,
            "points": 0,
            "is_cleared": True,
            "cleared_note": note_txt,
            "cleared_by": admin_user["id"],
            "cleared_at": now_iso,
        },
        returning=True,
    )
    return {"message": "บันทึกการแก้ไข/ล้างคะแนนพฤติกรรมเรียบร้อยแล้ว", "log": updated[0] if updated else None}


@app.post("/api/attendance/{record_id}/remediate")
async def remediate_absence(
    record_id: int,
    body: RemediateNoteRequest,
    admin_user: dict[str, Any] = Depends(require_admin),
    db: SupabaseClient = Depends(get_db),
):
    rows = await db.select(
        "attendance_records",
        select="id,student_code,status",
        filters={"id": f"eq.{record_id}"},
        limit=1,
    )
    if not rows:
        raise HTTPException(status_code=404, detail="ไม่พบรายการเช็คชื่อนี้")
    note_txt = clean_text(body.note) if body.note and body.note.strip() else "บำเพ็ญประโยชน์ชดเชยกิจกรรมแล้ว"
    now_iso = datetime.now(timezone.utc).isoformat()
    updated = await db.update(
        "attendance_records",
        filters={"id": f"eq.{record_id}"},
        payload={
            "status": "ชดเชยแล้ว",
            "remediated_note": note_txt,
            "remediated_by": admin_user["id"],
            "remediated_at": now_iso,
        },
        returning=True,
    )
    return {
        "message": "เปลี่ยนสถานะเป็น 'ชดเชยแล้ว' เรียบร้อย (ร้อยละไม่เข้าร่วมลดลงทันที)",
        "record": updated[0] if updated else None,
    }


@app.delete("/api/attendance/{record_id}")
async def delete_attendance_record(
    record_id: int,
    _admin: dict[str, Any] = Depends(require_admin),
    db: SupabaseClient = Depends(get_db),
):
    await db.delete("attendance_records", {"id": f"eq.{record_id}"})
    return {"message": "ลบรายการเช็คชื่อเรียบร้อยแล้ว"}


# ============================================================================
# 7. Statistics, Daily Report & Excel Export
# ============================================================================

@app.get("/api/reports/stats")
async def class_stats(
    class_name: str | None = Query(default=None),
    start_date: str | None = Query(default=None),
    end_date: str | None = Query(default=None),
    activity: str | None = Query(default=None),
    _user: dict[str, Any] = Depends(get_current_user),
    db: SupabaseClient = Depends(get_db),
):
    rows = await db.rpc(
        "get_class_stats",
        {
            "p_class_name": class_name or None,
            "p_start_date": start_date or None,
            "p_end_date": end_date or None,
            "p_activity": activity or None,
        },
    )
    return {"rows": rows}


@app.get("/api/reports/daily")
async def daily_report(
    report_date: str | None = Query(default=None, alias="date"),
    activity: str | None = Query(default=None),
    _user: dict[str, Any] = Depends(get_current_user),
    db: SupabaseClient = Depends(get_db),
):
    dt = report_date or today_bkk()
    data = await db.rpc(
        "get_daily_report",
        {"p_date": dt, "p_activity": activity or None},
    )
    return data


@app.get("/api/reports/export/excel")
async def export_excel(
    report_type: Literal["stats", "daily", "pins", "exam"] = Query(default="stats", alias="type"),
    class_name: str | None = Query(default=None),
    report_date: str | None = Query(default=None, alias="date"),
    start_date: str | None = Query(default=None),
    end_date: str | None = Query(default=None),
    activity: str | None = Query(default=None),
    current_user: dict[str, Any] = Depends(get_current_user),
    db: SupabaseClient = Depends(get_db),
):
    wb = Workbook()
    ws = wb.active
    header_fill = PatternFill("solid", fgColor="15803D")
    header_font = Font(bold=True, color="FFFFFF")

    if report_type == "exam":
        rows = await db.rpc("get_exam_eligibility_list", {"p_class_name": class_name or None})
        status_th = {
            "permitted": "อนุญาตเข้าสอบ",
            "pending": "รอตรวจระเบียบ",
            "denied": "ไม่อนุญาตเข้าสอบ",
            "ineligible": "ไม่มีสิทธิ์สอบ (<60%)",
        }
        ws.title = "สิทธิ์เข้าห้องสอบ"
        ws.append([
            "ชั้นเรียน",
            "เลขประจำตัว",
            "ชื่อ-สกุล",
            "% เข้าร่วม",
            "% ไม่เข้าร่วม",
            "อนุมัติพิเศษ",
            "เหตุผลพิเศษ",
            "ผม",
            "เสื้อ",
            "กางเกง",
            "รองเท้า",
            "เข็มขัด",
            "เล็บ",
            "สถานะเข้าสอบ",
            "ครูผู้ตรวจ",
        ])
        for r in rows:
            chk = r.get("checks") or {}
            ws.append([
                r["class_name"],
                r["student_code"],
                r["full_name"],
                float(r["participation_percent"]),
                float(r["absent_percent"]),
                "อนุมัติ" if r.get("override_approved") else "-",
                r.get("override_reason") or "",
                "ผ่าน" if chk.get("hair") else "-",
                "ผ่าน" if chk.get("shirt") else "-",
                "ผ่าน" if chk.get("pants") else "-",
                "ผ่าน" if chk.get("shoes") else "-",
                "ผ่าน" if chk.get("belt") else "-",
                "ผ่าน" if chk.get("nails") else "-",
                status_th.get(r["effective_status"], r["effective_status"]),
                r.get("approver_name") or "",
            ])
        widths = [11, 14, 30, 12, 13, 12, 24, 8, 8, 10, 10, 10, 8, 22, 22]
        filename = f"exam_permissions_{today_bkk()}.xlsx"

    elif report_type == "pins":
        if current_user["role"] != "admin":
            raise HTTPException(status_code=403, detail="เฉพาะผู้ดูแลระบบเท่านั้นที่ส่งออกรหัสยืนยัน 4 หลักได้")
        filters: dict[str, str] = {"is_active": "eq.true"}
        if class_name:
            filters["class_name"] = f"eq.{class_name}"
        students = await db.select(
            "students",
            select="class_name,student_code,full_name,verify_code",
            filters=filters,
            order="class_name.asc,student_code.asc",
        )
        ws.title = "รหัสยืนยันผู้ปกครอง"
        ws.append(["ชั้นเรียน", "เลขประจำตัว", "ชื่อ-สกุล", "รหัสยืนยัน 4 หลัก"])
        for s in students:
            ws.append([s["class_name"], s["student_code"], s["full_name"], s["verify_code"]])
        widths = [12, 16, 34, 22]
        filename = f"parent_pins_{today_bkk()}.xlsx"

    elif report_type == "daily":
        dt = report_date or today_bkk()
        data = await db.rpc("get_daily_report", {"p_date": dt, "p_activity": activity or None})
        ws.title = f"รายงาน_{dt}"
        ws.append([
            "ชั้นเรียน",
            "สถานะดำเนินการ",
            "นักเรียนในห้อง",
            "กิจกรรม",
            "เช็คชื่อรวม",
            "เข้าร่วม",
            "ไม่เข้าร่วม",
            "ลาป่วย",
            "ลากิจ",
        ])
        completed = data.get("completed_classes") or []
        pending = data.get("pending_classes") or []
        if completed or pending:
            for row in sorted(completed + pending, key=lambda x: x["class_name"]):
                ws.append([
                    row["class_name"],
                    "ดำเนินการแล้ว" if row.get("is_completed") else "ยังไม่ได้ดำเนินการ",
                    row.get("total_students", 0),
                    row.get("activities") or "-",
                    row.get("checked_count", 0),
                    row.get("present", 0),
                    row.get("absent", 0),
                    row.get("sick", 0),
                    row.get("personal", 0),
                ])
        else:
            for row in data.get("by_class", []):
                ws.append([
                    row["class_name"],
                    "ดำเนินการแล้ว",
                    row["total"],
                    row["activity"],
                    row["total"],
                    row["present"],
                    row["absent"],
                    row["sick"],
                    row["personal"],
                ])
        widths = [12, 20, 14, 28, 12, 12, 14, 12, 12]
        filename = f"daily_report_{dt}.xlsx"

    else:
        rows = await db.rpc(
            "get_class_stats",
            {
                "p_class_name": class_name or None,
                "p_start_date": start_date or None,
                "p_end_date": end_date or None,
                "p_activity": activity or None,
            },
        )
        ws.title = "สถิตินักเรียน"
        ws.append([
            "ชั้นเรียน",
            "เลขประจำตัว",
            "ชื่อ-สกุล",
            "เช็คชื่อรวม",
            "เข้าร่วม",
            "ไม่เข้าร่วม",
            "ลาป่วย",
            "ลากิจ",
            "ร้อยละไม่เข้าร่วม",
            "คะแนนพฤติกรรมสะสม",
        ])
        for r in rows:
            ws.append([
                r["class_name"],
                r["student_code"],
                r["full_name"],
                r["total_days"],
                r["present_count"],
                r["absent_count"],
                r["sick_count"],
                r["personal_count"],
                float(r["absent_percent"]),
                r["behavior_points"],
            ])
        widths = [12, 15, 32, 12, 12, 12, 10, 10, 18, 20]
        filename = f"student_stats_{today_bkk()}.xlsx"

    for idx, cell in enumerate(ws[1]):
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center")
        col_letter = chr(ord("A") + idx)
        if idx < len(widths):
            ws.column_dimensions[col_letter].width = widths[idx]

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ============================================================================
# 8. Student Management (Teacher reads; Admin creates/updates/resets PIN)
# ============================================================================

@app.get("/api/students")
async def list_students(
    class_name: str | None = Query(default=None),
    search: str | None = Query(default=None),
    include_inactive: bool = Query(default=False),
    current_user: dict[str, Any] = Depends(get_current_user),
    db: SupabaseClient = Depends(get_db),
):
    is_admin = current_user["role"] == "admin"
    fields = (
        "student_code,full_name,class_name,verify_code,is_active"
        if is_admin
        else "student_code,full_name,class_name,is_active"
    )
    filters: dict[str, str] = {}
    if not include_inactive:
        filters["is_active"] = "eq.true"
    if class_name:
        filters["class_name"] = f"eq.{class_name}"

    rows = await db.select(
        "students",
        select=fields,
        filters=filters,
        order="class_name.asc,student_code.asc",
    )
    if search:
        q = search.strip().lower()
        rows = [
            r
            for r in rows
            if q in r["student_code"].lower() or q in r["full_name"].lower()
        ]
    if not is_admin:
        for r in rows:
            r.pop("verify_code", None)
    return {"students": rows}


@app.post("/api/students", status_code=201)
async def create_student(
    body: StudentCreateRequest,
    _admin: dict[str, Any] = Depends(require_admin),
    db: SupabaseClient = Depends(get_db),
):
    code = body.student_code.strip()
    pin = body.verify_code or generate_verify_code(code)
    created = await db.insert(
        "students",
        {
            "student_code": code,
            "full_name": clean_text(body.full_name),
            "class_name": clean_text(body.class_name),
            "verify_code": pin,
            "is_active": True,
        },
        returning=True,
    )
    return {
        "message": f"เพิ่มนักเรียน {created[0]['full_name']} เรียบร้อยแล้ว (รหัสยืนยัน: {pin})",
        "student": created[0],
    }


@app.patch("/api/students/{student_code}")
async def update_student(
    student_code: str,
    body: StudentUpdateRequest,
    _admin: dict[str, Any] = Depends(require_admin),
    db: SupabaseClient = Depends(get_db),
):
    payload: dict[str, Any] = {}
    if body.full_name is not None:
        payload["full_name"] = clean_text(body.full_name)
    if body.class_name is not None:
        payload["class_name"] = clean_text(body.class_name)
    if body.verify_code is not None:
        payload["verify_code"] = body.verify_code
    if body.is_active is not None:
        payload["is_active"] = body.is_active

    if not payload:
        raise HTTPException(status_code=400, detail="ไม่มีข้อมูลที่ต้องการแก้ไข")

    updated = await db.update(
        "students",
        filters={"student_code": f"eq.{student_code.strip()}"},
        payload=payload,
        returning=True,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="ไม่พบข้อมูลนักเรียนรหัสนี้")
    return {"message": "อัปเดตข้อมูลนักเรียนเรียบร้อยแล้ว", "student": updated[0]}


@app.post("/api/students/{student_code}/reset-pin")
async def reset_student_pin(
    student_code: str,
    _admin: dict[str, Any] = Depends(require_admin),
    db: SupabaseClient = Depends(get_db),
):
    code = student_code.strip()
    new_pin = generate_verify_code(code)
    updated = await db.update(
        "students",
        filters={"student_code": f"eq.{code}"},
        payload={"verify_code": new_pin},
        returning=True,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="ไม่พบข้อมูลนักเรียนรหัสนี้")
    return {"message": f"สุ่มรหัสยืนยันใหม่เรียบร้อยแล้ว ({new_pin})", "student": updated[0]}


# ============================================================================
# 9. Teacher / Staff Account Management (Admin Only)
# ============================================================================

@app.get("/api/users")
async def list_users(
    _admin: dict[str, Any] = Depends(require_admin),
    db: SupabaseClient = Depends(get_db),
):
    rows = await db.select(
        "users",
        select="id,username,full_name,role,is_active,created_at",
        order="role.asc,username.asc",
    )
    return {"users": rows}


@app.post("/api/users", status_code=201)
async def create_user(
    body: UserCreateRequest,
    _admin: dict[str, Any] = Depends(require_admin),
    db: SupabaseClient = Depends(get_db),
):
    created = await db.insert(
        "users",
        {
            "username": body.username,
            "password_hash": hash_password(body.password),
            "full_name": clean_text(body.full_name),
            "role": body.role,
            "is_active": True,
        },
        returning=True,
    )
    u = created[0]
    return {
        "message": f"เพิ่มบัญชี {u['username']} ({u['role']}) เรียบร้อยแล้ว",
        "user": {
            "id": u["id"],
            "username": u["username"],
            "full_name": u["full_name"],
            "role": u["role"],
            "is_active": u["is_active"],
        },
    }


@app.patch("/api/users/{user_id}")
async def update_user(
    user_id: int,
    body: UserUpdateRequest,
    admin_user: dict[str, Any] = Depends(require_admin),
    db: SupabaseClient = Depends(get_db),
):
    if user_id == admin_user["id"] and (body.is_active is False or body.role == "teacher"):
        raise HTTPException(status_code=400, detail="ไม่สามารถปิดการใช้งานหรือลดสิทธิ์บัญชี Admin ของตัวเองได้")

    payload: dict[str, Any] = {}
    if body.full_name is not None:
        payload["full_name"] = clean_text(body.full_name)
    if body.role is not None:
        payload["role"] = body.role
    if body.is_active is not None:
        payload["is_active"] = body.is_active
    if body.new_password is not None:
        payload["password_hash"] = hash_password(body.new_password)

    if not payload:
        raise HTTPException(status_code=400, detail="ไม่มีข้อมูลที่ต้องการแก้ไข")

    updated = await db.update(
        "users",
        filters={"id": f"eq.{user_id}"},
        payload=payload,
        returning=True,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="ไม่พบบัญชีผู้ใช้นี้")
    u = updated[0]
    return {
        "message": "อัปเดตข้อมูลบัญชีผู้ใช้เรียบร้อยแล้ว",
        "user": {
            "id": u["id"],
            "username": u["username"],
            "full_name": u["full_name"],
            "role": u["role"],
            "is_active": u["is_active"],
        },
    }


# ============================================================================
# 10. Exam Permissions, 6-Point Inspection & Special Override (Phase 2)
# ============================================================================

@app.get("/api/exam/settings")
async def get_exam_settings(
    _user: dict[str, Any] = Depends(get_current_user),
    db: SupabaseClient = Depends(get_db),
):
    term_id = await get_active_term_id(db)
    rows = await db.select(
        "exam_settings",
        select="id,term_id,exam_title,min_participation_percent,start_date,end_date,activity_filter,updated_at",
        filters={"term_id": f"eq.{term_id}"},
        limit=1,
    )
    if not rows:
        return {
            "settings": {
                "term_id": term_id,
                "exam_title": "สอบปลายภาคเรียน ปีการศึกษา 2569",
                "min_participation_percent": 60.0,
                "start_date": None,
                "end_date": None,
                "activity_filter": "",
            }
        }
    return {"settings": rows[0]}


@app.patch("/api/exam/settings")
async def update_exam_settings(
    body: ExamSettingsUpdateRequest,
    _admin: dict[str, Any] = Depends(require_admin),
    db: SupabaseClient = Depends(get_db),
):
    term_id = await get_active_term_id(db)
    payload: dict[str, Any] = {"term_id": term_id}
    if body.exam_title is not None:
        payload["exam_title"] = clean_text(body.exam_title)
    if body.min_participation_percent is not None:
        payload["min_participation_percent"] = round(float(body.min_participation_percent), 2)
    if body.clear_dates:
        payload["start_date"] = None
        payload["end_date"] = None
    else:
        if body.start_date is not None:
            payload["start_date"] = body.start_date.isoformat()
        if body.end_date is not None:
            payload["end_date"] = body.end_date.isoformat()
    if body.activity_filter is not None:
        payload["activity_filter"] = clean_text(body.activity_filter) or None

    saved = await db.upsert(
        "exam_settings",
        payload,
        on_conflict="term_id",
        returning=True,
    )
    return {"message": "บันทึกการตั้งค่าวาระการสอบเรียบร้อยแล้ว", "settings": saved[0] if saved else payload}


@app.get("/api/exam/permissions")
async def list_exam_permissions(
    class_name: str | None = Query(default=None),
    status: str | None = Query(default=None),
    search: str | None = Query(default=None),
    _user: dict[str, Any] = Depends(get_current_user),
    db: SupabaseClient = Depends(get_db),
):
    all_rows = await db.rpc(
        "get_exam_eligibility_list",
        {"p_class_name": class_name or None, "p_student_code": None},
    )
    summary = {
        "total": len(all_rows),
        "permitted": sum(1 for r in all_rows if r["effective_status"] == "permitted"),
        "pending": sum(1 for r in all_rows if r["effective_status"] == "pending"),
        "denied": sum(1 for r in all_rows if r["effective_status"] == "denied"),
        "ineligible": sum(1 for r in all_rows if r["effective_status"] == "ineligible"),
        "override_count": sum(1 for r in all_rows if r.get("override_approved")),
    }
    filtered = all_rows
    if status:
        filtered = [r for r in filtered if r["effective_status"] == status]
    if search:
        q = search.strip().lower()
        filtered = [
            r for r in filtered
            if q in r["student_code"].lower() or q in r["full_name"].lower()
        ]
    return {"summary": summary, "rows": filtered}


@app.put("/api/exam/permissions/{student_code}")
async def save_exam_inspection(
    student_code: str,
    body: ExamInspectionRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
    db: SupabaseClient = Depends(get_db),
):
    code = student_code.strip()
    rows = await db.rpc("get_exam_eligibility_list", {"p_student_code": code})
    if not rows:
        raise HTTPException(status_code=404, detail="ไม่พบข้อมูลนักเรียนรหัสนี้")
    card = rows[0]

    if body.status == "permitted" and not card["is_activity_eligible"]:
        raise HTTPException(
            status_code=400,
            detail=(
                f"นักเรียนมีสัดส่วนเข้าร่วมกิจกรรม {card['participation_percent']}% "
                f"(ต่ำกว่าเกณฑ์ {card['min_participation_percent']}%) — ไม่มีสิทธิ์สอบ "
                "กรุณาให้ Admin อนุมัติสิทธิ์กรณีพิเศษก่อน"
            ),
        )

    term_id = await get_active_term_id(db)
    now_iso = datetime.now(timezone.utc).isoformat()
    payload: dict[str, Any] = {
        "student_code": code,
        "term_id": term_id,
        "checks": body.checks.model_dump(),
        "status": body.status,
        "note": clean_text(body.note) if body.note else None,
        "approver_name": current_user["full_name"],
        "approved_by": current_user["id"],
        "approved_at": now_iso if body.status in ("permitted", "denied") else None,
    }
    await db.upsert(
        "exam_permissions",
        payload,
        on_conflict="student_code,term_id",
        returning=False,
    )
    updated_rows = await db.rpc("get_exam_eligibility_list", {"p_student_code": code})
    return {
        "message": f"บันทึกผลตรวจระเบียบของ {card['full_name']} เรียบร้อยแล้ว",
        "card": updated_rows[0] if updated_rows else card,
    }


@app.post("/api/exam/permissions/{student_code}/override")
async def override_exam_eligibility(
    student_code: str,
    body: ExamOverrideRequest,
    admin_user: dict[str, Any] = Depends(require_admin),
    db: SupabaseClient = Depends(get_db),
):
    code = student_code.strip()
    rows = await db.rpc("get_exam_eligibility_list", {"p_student_code": code})
    if not rows:
        raise HTTPException(status_code=404, detail="ไม่พบข้อมูลนักเรียนรหัสนี้")
    card = rows[0]

    if body.approve and not (body.reason and body.reason.strip()):
        raise HTTPException(status_code=400, detail="กรุณาระบุเหตุผลการอนุมัติสิทธิ์สอบกรณีพิเศษ")

    term_id = await get_active_term_id(db)
    now_iso = datetime.now(timezone.utc).isoformat()
    payload: dict[str, Any] = {
        "student_code": code,
        "term_id": term_id,
        "checks": card.get("checks") or {"hair": False, "shirt": False, "pants": False, "shoes": False, "belt": False, "nails": False},
        "override_approved": body.approve,
        "override_reason": clean_text(body.reason) if body.approve and body.reason else None,
        "override_by": admin_user["id"] if body.approve else None,
        "override_approver_name": admin_user["full_name"] if body.approve else None,
        "override_at": now_iso if body.approve else None,
    }
    if not body.approve and card.get("raw_status") == "permitted" and float(card["participation_percent"]) < float(card["min_participation_percent"]):
        payload["status"] = "pending"

    await db.upsert(
        "exam_permissions",
        payload,
        on_conflict="student_code,term_id",
        returning=False,
    )
    updated_rows = await db.rpc("get_exam_eligibility_list", {"p_student_code": code})
    msg = (
        f"อนุมัติสิทธิ์สอบกรณีพิเศษให้ {card['full_name']} เรียบร้อยแล้ว"
        if body.approve
        else f"ยกเลิกการอนุมัติกรณีพิเศษของ {card['full_name']} แล้ว"
    )
    return {"message": msg, "card": updated_rows[0] if updated_rows else card}


@app.post("/api/exam/reset")
async def reset_exam_permissions(
    _admin: dict[str, Any] = Depends(require_admin),
    db: SupabaseClient = Depends(get_db),
):
    term_id = await get_active_term_id(db)
    await db.delete("exam_permissions", {"term_id": f"eq.{term_id}"})
    return {"message": "รีเซ็ตข้อมูลตรวจระเบียบเข้าห้องสอบของภาคเรียนปัจจุบันเรียบร้อยแล้ว"}
