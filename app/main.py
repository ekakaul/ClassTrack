import csv
import hashlib
import io
import os
import secrets
from contextlib import asynccontextmanager
from datetime import date, datetime, time, timedelta, timezone
from typing import List, Optional
from urllib.parse import quote

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Form, HTTPException, Request, Security, status
from fastapi.responses import HTMLResponse, RedirectResponse, StreamingResponse
from fastapi.security import APIKeyHeader
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session
from starlette.middleware.sessions import SessionMiddleware

from . import models, schemas
from .database import Base, SessionLocal, engine, get_db

load_dotenv()

SECRET_KEY = os.getenv("SECRET_KEY", "dev-secret-key-change-in-production")
API_KEY = os.getenv("API_KEY", "dev-api-key-12345")
TEACHER_NAME = os.getenv("TEACHER_NAME", "Prof. Sharma")
TEACHER_EMAIL = os.getenv("TEACHER_EMAIL", "teacher@university.edu").strip().lower()
TEACHER_PASSWORD = os.getenv("TEACHER_PASSWORD", "teacher123")
DEFAULTER_THRESHOLD = 75.0


def hash_password(raw_password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", raw_password.encode(), salt.encode(), 100_000
    ).hex()
    return f"{salt}${digest}"


def verify_password(raw_password: str, stored_hash: str) -> bool:
    try:
        salt, digest = stored_hash.split("$", 1)
        check = hashlib.pbkdf2_hmac(
            "sha256", raw_password.encode(), salt.encode(), 100_000
        ).hex()
        return secrets.compare_digest(check, digest)
    except ValueError:
        return False


def seed_default_teacher():
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        existing = (
            db.query(models.User).filter(models.User.email == TEACHER_EMAIL).first()
        )
        if not existing:
            db.add(
                models.User(
                    name=TEACHER_NAME,
                    email=TEACHER_EMAIL,
                    password_hash=hash_password(TEACHER_PASSWORD),
                    role="teacher",
                )
            )
            db.commit()
    finally:
        db.close()


@asynccontextmanager
async def lifespan(app: FastAPI):
    seed_default_teacher()
    yield


app = FastAPI(title="ClassTrack Attendance System", version="2.3.0", lifespan=lifespan)
templates = Jinja2Templates(directory="templates")

app.add_middleware(SessionMiddleware, secret_key=SECRET_KEY, same_site="lax")
api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


# ==========================================
# Auth Helpers
# ==========================================
def get_current_teacher(request: Request, db: Session) -> Optional[models.User]:
    teacher_id = request.session.get("teacher_id")
    if not teacher_id:
        return None
    return (
        db.query(models.User)
        .filter(models.User.id == teacher_id, models.User.role == "teacher")
        .first()
    )


def get_current_student(request: Request, db: Session) -> Optional[models.User]:
    student_id = request.session.get("student_id")
    if not student_id:
        return None
    return (
        db.query(models.User)
        .filter(models.User.id == student_id, models.User.role == "student")
        .first()
    )


def require_teacher(request: Request, db: Session = Depends(get_db)) -> models.User:
    teacher = get_current_teacher(request, db)
    if not teacher:
        raise HTTPException(
            status_code=status.HTTP_303_SEE_OTHER,
            headers={"Location": "/login?msg=Please+sign+in+as+teacher&msg_type=error"},
        )
    return teacher


def require_api_key(api_key: Optional[str] = Security(api_key_header)):
    if not api_key or not secrets.compare_digest(api_key, API_KEY):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing X-API-Key header",
        )


# ==========================================
# Root & Shared Logout
# ==========================================
@app.get("/")
def root_redirect(request: Request, db: Session = Depends(get_db)):
    if get_current_teacher(request, db):
        return RedirectResponse(url="/dashboard", status_code=status.HTTP_303_SEE_OTHER)
    if get_current_student(request, db):
        return RedirectResponse(url="/student", status_code=status.HTTP_303_SEE_OTHER)
    return RedirectResponse(url="/student/login", status_code=status.HTTP_303_SEE_OTHER)


@app.get("/logout")
def logout(request: Request):
    was_teacher = bool(request.session.get("teacher_id"))
    request.session.clear()
    msg = quote("Signed out successfully.")
    target = "/login" if was_teacher else "/student/login"
    return RedirectResponse(
        url=f"{target}?msg={msg}", status_code=status.HTTP_303_SEE_OTHER
    )


# ==========================================
# Student Authentication & Class Attendance
# ==========================================
@app.get("/student/login", response_class=HTMLResponse)
def student_login_page(
    request: Request,
    msg: Optional[str] = None,
    msg_type: str = "success",
    db: Session = Depends(get_db),
):
    if get_current_student(request, db):
        return RedirectResponse(url="/student", status_code=status.HTTP_303_SEE_OTHER)
    return templates.TemplateResponse(
        request=request,
        name="student_login.html",
        context={
            "teacher_user": get_current_teacher(request, db),
            "student_user": None,
            "message": msg,
            "message_type": msg_type,
        },
    )


@app.post("/student/login")
def student_login_submit(
    request: Request,
    email: str = Form(...),
    password: str = Form(...),
    db: Session = Depends(get_db),
):
    user = (
        db.query(models.User)
        .filter(
            models.User.email == email.strip().lower(), models.User.role == "student"
        )
        .first()
    )
    if not user or not verify_password(password, user.password_hash):
        err = quote("Invalid student email or password.")
        return RedirectResponse(
            url=f"/student/login?msg={err}&msg_type=error",
            status_code=status.HTTP_303_SEE_OTHER,
        )

    request.session.clear()
    request.session["student_id"] = user.id
    return RedirectResponse(url="/student", status_code=status.HTTP_303_SEE_OTHER)


@app.get("/student", response_class=HTMLResponse)
def student_portal(
    request: Request,
    msg: Optional[str] = None,
    msg_type: str = "success",
    db: Session = Depends(get_db),
):
    student = get_current_student(request, db)
    if not student:
        return RedirectResponse(
            url="/student/login?msg=Please+sign+in+first&msg_type=error",
            status_code=status.HTTP_303_SEE_OTHER,
        )

    today = datetime.now(timezone.utc).date()
    todays_sessions = (
        db.query(models.ClassSession)
        .filter(models.ClassSession.date == today)
        .order_by(models.ClassSession.cutoff_time)
        .all()
    )
    student_logs = (
        db.query(models.AttendanceLog)
        .filter(models.AttendanceLog.user_id == student.id)
        .order_by(models.AttendanceLog.date.desc(), models.AttendanceLog.id.desc())
        .all()
    )
    log_by_session = {log.session_id: log for log in student_logs}

    classes = [{"session": s, "log": log_by_session.get(s.id)} for s in todays_sessions]

    return templates.TemplateResponse(
        request=request,
        name="student_portal.html",
        context={
            "teacher_user": None,
            "student_user": student,
            "today": today.isoformat(),
            "classes": classes,
            "history": student_logs,
            "message": msg,
            "message_type": msg_type,
        },
    )


@app.post("/student/mark")
def student_mark_attendance(
    request: Request,
    session_id: int = Form(...),
    db: Session = Depends(get_db),
):
    student = get_current_student(request, db)
    if not student:
        return RedirectResponse(
            url="/student/login?msg=Session+expired&msg_type=error",
            status_code=status.HTTP_303_SEE_OTHER,
        )

    class_session = (
        db.query(models.ClassSession)
        .filter(models.ClassSession.id == session_id)
        .first()
    )
    if not class_session:
        err = quote("Class session not found.")
        return RedirectResponse(
            url=f"/student?msg={err}&msg_type=error",
            status_code=status.HTTP_303_SEE_OTHER,
        )

    if not class_session.is_open:
        err = quote("Attendance for this class has been closed by the teacher.")
        return RedirectResponse(
            url=f"/student?msg={err}&msg_type=error",
            status_code=status.HTTP_303_SEE_OTHER,
        )

    existing = (
        db.query(models.AttendanceLog)
        .filter(
            models.AttendanceLog.user_id == student.id,
            models.AttendanceLog.session_id == class_session.id,
        )
        .first()
    )
    if existing:
        err = quote("You have already marked attendance for this class.")
        return RedirectResponse(
            url=f"/student?msg={err}&msg_type=error",
            status_code=status.HTTP_303_SEE_OTHER,
        )

    now = datetime.now(timezone.utc)
    computed_status = "late" if now.time() > class_session.cutoff_time else "present"

    log = models.AttendanceLog(
        user_id=student.id,
        session_id=class_session.id,
        date=class_session.date,
        status=computed_status,
        verified=False,
        check_in_time=now,
    )
    db.add(log)
    db.commit()

    msg = quote(
        f"Marked {computed_status.upper()} for {class_session.course_code} (Pending teacher review)."
    )
    return RedirectResponse(
        url=f"/student?msg={msg}", status_code=status.HTTP_303_SEE_OTHER
    )


# ==========================================
# Teacher Auth & Verification Routes (No Signup)
# ==========================================
@app.get("/login", response_class=HTMLResponse)
def login_page(
    request: Request,
    msg: Optional[str] = None,
    msg_type: str = "success",
    db: Session = Depends(get_db),
):
    if get_current_teacher(request, db):
        return RedirectResponse(url="/dashboard", status_code=status.HTTP_303_SEE_OTHER)

    return templates.TemplateResponse(
        request=request,
        name="login.html",
        context={
            "teacher_user": None,
            "student_user": get_current_student(request, db),
            "message": msg,
            "message_type": msg_type,
        },
    )


@app.post("/login")
def login_submit(
    request: Request,
    email: str = Form(...),
    password: str = Form(...),
    db: Session = Depends(get_db),
):
    teacher = (
        db.query(models.User)
        .filter(
            models.User.email == email.strip().lower(), models.User.role == "teacher"
        )
        .first()
    )
    if not teacher or not verify_password(password, teacher.password_hash):
        err = quote("Invalid teacher email or password.")
        return RedirectResponse(
            url=f"/login?msg={err}&msg_type=error",
            status_code=status.HTTP_303_SEE_OTHER,
        )

    request.session.clear()
    request.session["teacher_id"] = teacher.id
    return RedirectResponse(url="/dashboard", status_code=status.HTTP_303_SEE_OTHER)


@app.get("/dashboard", response_class=HTMLResponse)
def admin_dashboard(
    request: Request,
    target_date: Optional[date] = None,
    session_id: Optional[int] = None,
    msg: Optional[str] = None,
    msg_type: str = "success",
    teacher: models.User = Depends(require_teacher),
    db: Session = Depends(get_db),
):
    selected_date = target_date or datetime.now(timezone.utc).date()
    sessions = (
        db.query(models.ClassSession)
        .filter(models.ClassSession.date == selected_date)
        .order_by(models.ClassSession.cutoff_time)
        .all()
    )

    active_session = None
    if sessions:
        active_session = next((s for s in sessions if s.id == session_id), sessions[0])

    students = (
        db.query(models.User)
        .filter(models.User.role == "student")
        .order_by(models.User.name)
        .all()
    )

    roster = []
    if active_session:
        logs = (
            db.query(models.AttendanceLog)
            .filter(models.AttendanceLog.session_id == active_session.id)
            .all()
        )
        log_by_user = {log.user_id: log for log in logs}
        for student in students:
            log = log_by_user.get(student.id)
            roster.append(
                {
                    "user": student,
                    "log": log,
                    "status": log.status if log else "unmarked",
                    "check_in": log.check_in_time.strftime("%H:%M")
                    if (log and log.check_in_time)
                    else "—",
                }
            )

    return templates.TemplateResponse(
        request=request,
        name="dashboard.html",
        context={
            "teacher_user": teacher,
            "student_user": None,
            "selected_date": selected_date.isoformat(),
            "sessions": sessions,
            "active_session": active_session,
            "roster": roster,
            "message": msg,
            "message_type": msg_type,
        },
    )


@app.post("/web/sessions", dependencies=[Depends(require_teacher)])
def web_create_session(
    course_code: str = Form(...),
    title: str = Form(...),
    session_date: date = Form(..., alias="date"),
    cutoff_time: time = Form(...),
    db: Session = Depends(get_db),
):
    new_session = models.ClassSession(
        course_code=course_code.strip().upper(),
        title=title.strip(),
        date=session_date,
        cutoff_time=cutoff_time,
        is_open=True,
    )
    db.add(new_session)
    db.commit()
    db.refresh(new_session)
    msg = quote(f"Created class {new_session.course_code}: {new_session.title}.")
    return RedirectResponse(
        url=f"/dashboard?target_date={session_date.isoformat()}&session_id={new_session.id}&msg={msg}",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@app.post("/web/sessions/{session_id}/toggle", dependencies=[Depends(require_teacher)])
def web_toggle_session(
    session_id: int,
    target_date: date = Form(...),
    db: Session = Depends(get_db),
):
    s = (
        db.query(models.ClassSession)
        .filter(models.ClassSession.id == session_id)
        .first()
    )
    if s:
        s.is_open = not s.is_open
        db.commit()
    return RedirectResponse(
        url=f"/dashboard?target_date={target_date.isoformat()}&session_id={session_id}&msg={quote('Class status updated.')}",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@app.post(
    "/web/sessions/{session_id}/verify-all", dependencies=[Depends(require_teacher)]
)
def web_verify_all(
    session_id: int,
    target_date: date = Form(...),
    db: Session = Depends(get_db),
):
    logs = (
        db.query(models.AttendanceLog)
        .filter(models.AttendanceLog.session_id == session_id)
        .all()
    )
    for log in logs:
        log.verified = True
    db.commit()
    msg = quote("All submitted entries for this class are now verified.")
    return RedirectResponse(
        url=f"/dashboard?target_date={target_date.isoformat()}&session_id={session_id}&msg={msg}",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@app.post("/web/users", dependencies=[Depends(require_teacher)])
def web_create_student(
    name: str = Form(...),
    email: str = Form(...),
    password: str = Form("student123"),
    db: Session = Depends(get_db),
):
    clean_email = email.strip().lower()
    existing = db.query(models.User).filter(models.User.email == clean_email).first()
    if existing:
        err = quote("Email already registered.")
        return RedirectResponse(
            url=f"/dashboard?msg={err}&msg_type=error",
            status_code=status.HTTP_303_SEE_OTHER,
        )

    db.add(
        models.User(
            name=name.strip(),
            email=clean_email,
            password_hash=hash_password(password),
            role="student",
        )
    )
    db.commit()
    msg = quote(f"Registered student {name.strip()}.")
    return RedirectResponse(
        url=f"/dashboard?msg={msg}", status_code=status.HTTP_303_SEE_OTHER
    )


@app.post("/web/override", dependencies=[Depends(require_teacher)])
def web_override_attendance(
    user_id: int = Form(...),
    session_id: int = Form(...),
    target_date: date = Form(...),
    status_val: str = Form(..., alias="status"),
    db: Session = Depends(get_db),
):
    if status_val not in ("present", "late", "absent"):
        err = quote("Invalid attendance status.")
        return RedirectResponse(
            url=f"/dashboard?target_date={target_date.isoformat()}&session_id={session_id}&msg={err}&msg_type=error",
            status_code=status.HTTP_303_SEE_OTHER,
        )

    log = (
        db.query(models.AttendanceLog)
        .filter(
            models.AttendanceLog.user_id == user_id,
            models.AttendanceLog.session_id == session_id,
        )
        .first()
    )
    now = datetime.now(timezone.utc)

    if log:
        log.status = status_val
        log.verified = True
        if status_val in ("present", "late") and not log.check_in_time:
            log.check_in_time = now
        elif status_val == "absent":
            log.check_in_time = None
    else:
        log = models.AttendanceLog(
            user_id=user_id,
            session_id=session_id,
            date=target_date,
            status=status_val,
            verified=True,
            check_in_time=now if status_val in ("present", "late") else None,
        )
        db.add(log)

    db.commit()
    msg = quote("Attendance updated & verified.")
    return RedirectResponse(
        url=f"/dashboard?target_date={target_date.isoformat()}&session_id={session_id}&msg={msg}",
        status_code=status.HTTP_303_SEE_OTHER,
    )


# ==========================================
# Statistical Analysis & CSV Export
# ==========================================
def compute_attendance_summary(
    db: Session,
    start_date: date,
    end_date: date,
    defaulters_only: bool = False,
):
    students = (
        db.query(models.User)
        .filter(models.User.role == "student")
        .order_by(models.User.name)
        .all()
    )
    sessions = (
        db.query(models.ClassSession)
        .filter(
            models.ClassSession.date >= start_date, models.ClassSession.date <= end_date
        )
        .order_by(models.ClassSession.date.asc())
        .all()
    )
    logs = (
        db.query(models.AttendanceLog)
        .filter(
            models.AttendanceLog.date >= start_date,
            models.AttendanceLog.date <= end_date,
        )
        .all()
    )

    total_classes = len(sessions)
    logs_by_user = {}
    logs_by_session = {}
    for log in logs:
        logs_by_user.setdefault(log.user_id, []).append(log)
        logs_by_session.setdefault(log.session_id, []).append(log)

    # 1. Per-Student Metrics (Attendance Rate, Punctuality Ratio, Defaulter Status)
    summary = []
    total_attended = 0
    total_late = 0
    verified_count = sum(1 for l in logs if l.verified)
    defaulter_count = 0

    for student in students:
        s_logs = logs_by_user.get(student.id, [])
        present_cnt = sum(1 for l in s_logs if l.status == "present")
        late_cnt = sum(1 for l in s_logs if l.status == "late")
        absent_cnt = sum(1 for l in s_logs if l.status == "absent")
        verified_cnt = sum(1 for l in s_logs if l.verified)

        attended = present_cnt + late_cnt
        rate = round((attended / total_classes) * 100, 1) if total_classes > 0 else 0.0
        punctuality = round((present_cnt / attended) * 100, 1) if attended > 0 else 0.0
        is_defaulter = total_classes > 0 and rate < DEFAULTER_THRESHOLD

        if is_defaulter:
            defaulter_count += 1

        total_attended += attended
        total_late += late_cnt

        row = {
            "name": student.name,
            "email": student.email,
            "present": present_cnt,
            "late": late_cnt,
            "absent": absent_cnt,
            "verified": verified_cnt,
            "rate": rate,
            "punctuality": punctuality,
            "is_defaulter": is_defaulter,
        }
        if not defaulters_only or is_defaulter:
            summary.append(row)

    # 2. Course-Wise Breakdown
    course_stats = {}
    for s in sessions:
        c = course_stats.setdefault(
            s.course_code, {"sessions": 0, "present": 0, "late": 0}
        )
        c["sessions"] += 1
        s_logs = logs_by_session.get(s.id, [])
        c["present"] += sum(1 for l in s_logs if l.status == "present")
        c["late"] += sum(1 for l in s_logs if l.status == "late")

    num_students = max(len(students), 1)
    course_breakdown = []
    for code, data in sorted(course_stats.items()):
        possible_c = data["sessions"] * num_students
        attended_c = data["present"] + data["late"]
        c_rate = round((attended_c / possible_c) * 100, 1) if possible_c > 0 else 0.0
        course_breakdown.append(
            {
                "course_code": code,
                "sessions": data["sessions"],
                "rate": c_rate,
            }
        )

    # 3. Daily Trend Series (for Chart.js)
    daily_map = {}
    for s in sessions:
        d_str = s.date.isoformat()
        d_entry = daily_map.setdefault(d_str, {"present": 0, "late": 0, "sessions": 0})
        d_entry["sessions"] += 1
        s_logs = logs_by_session.get(s.id, [])
        d_entry["present"] += sum(1 for l in s_logs if l.status == "present")
        d_entry["late"] += sum(1 for l in s_logs if l.status == "late")

    trend_labels = sorted(daily_map.keys())
    trend_rates = []
    for d_str in trend_labels:
        entry = daily_map[d_str]
        possible_d = entry["sessions"] * num_students
        att_d = entry["present"] + entry["late"]
        trend_rates.append(
            round((att_d / possible_d) * 100, 1) if possible_d > 0 else 0.0
        )

    possible = len(students) * total_classes
    overall_rate = round((total_attended / possible) * 100, 1) if possible > 0 else 0.0

    kpis = {
        "total_classes": total_classes,
        "overall_rate": overall_rate,
        "total_late": total_late,
        "verified_count": verified_count,
        "defaulter_count": defaulter_count,
    }
    charts = {
        "course_labels": [c["course_code"] for c in course_breakdown],
        "course_rates": [c["rate"] for c in course_breakdown],
        "trend_labels": trend_labels,
        "trend_rates": trend_rates,
    }
    return summary, kpis, course_breakdown, charts


@app.get("/reports", response_class=HTMLResponse)
def reports_page(
    request: Request,
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    defaulters_only: bool = False,
    teacher: models.User = Depends(require_teacher),
    db: Session = Depends(get_db),
):
    today = datetime.now(timezone.utc).date()
    s_date = start_date or (today - timedelta(days=30))
    e_date = end_date or today
    summary, kpis, course_breakdown, charts = compute_attendance_summary(
        db, s_date, e_date, defaulters_only=defaulters_only
    )

    return templates.TemplateResponse(
        request=request,
        name="reports.html",
        context={
            "teacher_user": teacher,
            "student_user": None,
            "start_date": s_date.isoformat(),
            "end_date": e_date.isoformat(),
            "defaulters_only": defaulters_only,
            "threshold": DEFAULTER_THRESHOLD,
            "summary": summary,
            "kpis": kpis,
            "course_breakdown": course_breakdown,
            "charts": charts,
        },
    )


def sanitize_csv_cell(value: str) -> str:
    if value and value[0] in ("=", "+", "-", "@", "\t", "\r"):
        return f"'{value}"
    return value


@app.get("/reports/export.csv", dependencies=[Depends(require_teacher)])
def export_attendance_csv(
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    defaulters_only: bool = False,
    db: Session = Depends(get_db),
):
    today = datetime.now(timezone.utc).date()
    s_date = start_date or (today - timedelta(days=30))
    e_date = end_date or today

    summary, _, _, _ = compute_attendance_summary(
        db, s_date, e_date, defaulters_only=defaulters_only
    )

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(
        [
            "Student Name",
            "Email",
            "Present",
            "Late",
            "Absent",
            "Verified Entries",
            "Attendance Rate (%)",
            "Punctuality Ratio (%)",
            "Standing (<75% Defaulter)",
        ]
    )

    for item in summary:
        writer.writerow(
            [
                sanitize_csv_cell(item["name"]),
                sanitize_csv_cell(item["email"]),
                item["present"],
                item["late"],
                item["absent"],
                item["verified"],
                item["rate"],
                item["punctuality"],
                "DEFAULTER" if item["is_defaulter"] else "Good Standing",
            ]
        )

    output.seek(0)
    prefix = "defaulters" if defaulters_only else "attendance_summary"
    filename = f"{prefix}_{s_date.isoformat()}_to_{e_date.isoformat()}.csv"
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ==========================================
# REST API Routes (Protected by X-API-Key)
# ==========================================
@app.post(
    "/users/",
    response_model=schemas.UserResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_api_key)],
)
def create_user(user: schemas.UserCreate, db: Session = Depends(get_db)):
    existing = (
        db.query(models.User).filter(models.User.email == user.email.lower()).first()
    )
    if existing:
        raise HTTPException(status_code=400, detail="Email already registered")
    db_user = models.User(
        name=user.name,
        email=user.email.lower(),
        password_hash=hash_password(user.password),
        role=user.role,
    )
    db.add(db_user)
    db.commit()
    db.refresh(db_user)
    return db_user


@app.get(
    "/users/",
    response_model=List[schemas.UserResponse],
    dependencies=[Depends(require_api_key)],
)
def list_users(db: Session = Depends(get_db)):
    return db.query(models.User).all()


@app.post(
    "/sessions/",
    response_model=schemas.ClassSessionResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_api_key)],
)
def create_session(payload: schemas.ClassSessionCreate, db: Session = Depends(get_db)):
    db_session = models.ClassSession(**payload.model_dump())
    db.add(db_session)
    db.commit()
    db.refresh(db_session)
    return db_session
