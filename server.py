"""
EduTrack AI - الخادم (Backend)

التشغيل:
    python server.py              تشغيل عادي      http://localhost:8000
    python server.py --https      تشغيل مشفّر (يلزم لكاميرا الجوال)
    python server.py --set-password   تغيير كلمة مرور المدرّس
"""
import argparse
import csv
import getpass
import hashlib
import hmac
import io
import json
import os
import secrets
import socket
import sqlite3
import time
from collections import Counter
from datetime import date
from pathlib import Path

import qrcode
import uvicorn
from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import store
from database import (
    DB_PATH,
    init_db,
    list_students,
    create_session,
    mark_attendance,
    get_session_attendance,
)

BASE_DIR = Path(__file__).resolve().parent
INDEX_FILE = BASE_DIR / "web" / "index.html"
UPLOAD_DIR = BASE_DIR / "uploads"
CERT_DIR = BASE_DIR / "certs"
CONFIG_PATH = BASE_DIR / "edutrack_config.json"
UPLOAD_DIR.mkdir(exist_ok=True)

init_db()
store.init_extra()

DEMO = os.environ.get("EDUTRACK_DEMO") == "1"
if DEMO:  # نسخة عرض ببيانات وهمية (للاستضافة العامة)
    try:
        import demo
        if demo.seed():
            print("تم تحميل البيانات التجريبية الوهمية.")
    except Exception as exc:
        print(f"تعذّر تحميل البيانات التجريبية: {type(exc).__name__}: {exc}")

app = FastAPI(title="EduTrack AI", docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/assets", StaticFiles(directory=BASE_DIR / "web" / "assets"), name="assets")

RUNTIME = {"port": 8000, "scheme": "http"}


# ===========================================================================
# كلمة مرور المدرّس
# ===========================================================================
COOKIE = "edutrack_session"
SESSIONS = {}  # token -> وقت الانتهاء
FAILS = {}     # ip -> أوقات المحاولات الفاشلة
_PW_ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"


def _hash(password, salt_hex):
    return hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt_hex), 200_000).hex()


def _new_cfg(password):
    salt = secrets.token_hex(16)
    return {"salt": salt, "hash": _hash(password, salt)}


def set_password_cli():
    pw = getpass.getpass("كلمة المرور الجديدة: ")
    if len(pw) < 6:
        print("يجب ألا تقل عن 6 أحرف.")
        return
    if pw != getpass.getpass("أعد كتابتها: "):
        print("غير متطابقتين.")
        return
    CONFIG_PATH.write_text(json.dumps(_new_cfg(pw)), encoding="utf-8")
    print("تم تغيير كلمة المرور.")


def load_auth():
    env_pw = os.environ.get("EDUTRACK_TEACHER_PASSWORD")
    if env_pw:
        return _new_cfg(env_pw)
    if CONFIG_PATH.exists():
        return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    pw = "".join(secrets.choice(_PW_ALPHABET) for _ in range(8))
    CONFIG_PATH.write_text(json.dumps(_new_cfg(pw)), encoding="utf-8")
    print("\n" + "=" * 56)
    print("  كلمة مرور المدرّس (تظهر هذه المرة فقط، احفظها):")
    print(f"        {pw}")
    print("  لتغييرها لاحقاً:  python server.py --set-password")
    print("=" * 56 + "\n")
    return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))


AUTH = load_auth()


def require_teacher(request: Request):
    token = request.cookies.get(COOKIE)
    expires = SESSIONS.get(token or "")
    if not expires or expires < time.time():
        SESSIONS.pop(token or "", None)
        raise HTTPException(status_code=401, detail="يلزم تسجيل دخول المدرّس.")
    return True


class LoginIn(BaseModel):
    password: str


@app.post("/api/login")
def api_login(body: LoginIn, request: Request, response: Response):
    ip = request.client.host if request.client else "?"
    now = time.time()
    recent = [t for t in FAILS.get(ip, []) if now - t < 600]
    if len(recent) >= 5:
        raise HTTPException(status_code=429, detail="محاولات كثيرة خاطئة. انتظر 10 دقائق.")
    if not hmac.compare_digest(_hash(body.password, AUTH["salt"]), AUTH["hash"]):
        recent.append(now)
        FAILS[ip] = recent
        raise HTTPException(status_code=401, detail="كلمة المرور غير صحيحة.")
    FAILS.pop(ip, None)
    for tok in [t for t, e in SESSIONS.items() if e < now]:
        SESSIONS.pop(tok, None)
    token = secrets.token_urlsafe(32)
    SESSIONS[token] = now + 8 * 3600
    response.set_cookie(
        COOKIE, token, httponly=True, samesite="lax", max_age=8 * 3600,
        secure=request.url.scheme == "https",
    )
    return {"ok": True}


@app.post("/api/logout")
def api_logout(request: Request, response: Response):
    SESSIONS.pop(request.cookies.get(COOKIE) or "", None)
    response.delete_cookie(COOKIE)
    return {"ok": True}


@app.get("/api/me")
def api_me(request: Request):
    expires = SESSIONS.get(request.cookies.get(COOKIE) or "")
    return {"authed": bool(expires and expires > time.time())}


# ===========================================================================
# أدوات مساعدة
# ===========================================================================
_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")


def norm(text):
    """يحوّل الأرقام العربية/الفارسية إلى 0-9 ويحذف المسافات."""
    return (text or "").translate(_DIGITS).strip()


def db_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def get_session_by_id(session_id: int):
    with db_connection() as conn:
        return conn.execute(
            "SELECT id, name, session_date FROM sessions WHERE id = ?", (session_id,)
        ).fetchone()


def get_session_by_code(code: str):
    with db_connection() as conn:
        return conn.execute(
            "SELECT id, name, session_date FROM sessions WHERE name = ?", (code,)
        ).fetchone()


def make_qr_png(text: str) -> bytes:
    qr = qrcode.QRCode(box_size=12, border=3)
    qr.add_data(text)
    qr.make(fit=True)
    buffer = io.BytesIO()
    qr.make_image(fill_color="black", back_color="white").save(buffer, format="PNG")
    return buffer.getvalue()


def csv_response(filename, header, rows):
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(header)
    writer.writerows(rows)
    data = ("\ufeff" + buf.getvalue()).encode("utf-8")  # BOM ليفتح Excel العربية صحيحاً
    return Response(
        content=data,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def normalize_importance(obj):
    try:
        import pandas as pd
    except Exception:  # pragma: no cover
        pd = None
    if pd is not None and isinstance(obj, pd.DataFrame):
        obj = obj.iloc[:, 0]
    if pd is not None and isinstance(obj, pd.Series):
        return [{"feature": str(k), "value": float(v)} for k, v in obj.items()]
    if isinstance(obj, dict):
        return [{"feature": str(k), "value": float(v)} for k, v in obj.items()]
    if isinstance(obj, (list, tuple)):
        return [
            {"feature": str(i[0]), "value": float(i[1])}
            for i in obj
            if isinstance(i, (list, tuple)) and len(i) == 2
        ]
    raise ValueError("شكل بيانات أهمية المؤشرات غير معروف")


_MODEL = {"module": None, "error": None, "tried": False}


def get_model():
    """يحمّل model.py مرة واحدة. يرجع (الوحدة، رسالة الخطأ)."""
    if not _MODEL["tried"]:
        _MODEL["tried"] = True
        try:
            import model  # noqa: WPS433
            _MODEL["module"] = model
        except Exception as exc:
            _MODEL["error"] = f"{type(exc).__name__}: {exc}"
    return _MODEL["module"], _MODEL["error"]


def require_model():
    module, err = get_model()
    if module is None:
        raise HTTPException(status_code=503, detail=f"تعذّر تحميل النموذج: {err}")
    return module


# ===========================================================================
# الصفحة الرئيسية ومعلومات الخادم
# ===========================================================================
@app.get("/", include_in_schema=False)
def home():
    return FileResponse(INDEX_FILE, headers={"Cache-Control": "no-cache"})


def local_ip():
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"


def site_urls():
    scheme, port = RUNTIME["scheme"], RUNTIME["port"]
    return {
        "local": f"{scheme}://localhost:{port}",
        "network": f"{scheme}://{local_ip()}:{port}",
        "https": scheme == "https",
        "demo": DEMO,
        "hint": os.environ.get("EDUTRACK_DEMO_HINT", "") if DEMO else "",
    }


@app.get("/api/server-info")
def api_server_info():
    return site_urls()


@app.get("/api/site-qr.png")
def api_site_qr(url: str = ""):
    target = url.strip()
    if not (target.startswith("http://") or target.startswith("https://")) or len(target) > 200:
        target = site_urls()["network"]
    return Response(content=make_qr_png(target), media_type="image/png")


# ===========================================================================
# الجلسات (المحاضرات) - للمدرّس
# ===========================================================================
@app.post("/api/sessions")
def api_create_session(_=Depends(require_teacher)):
    code = "EDU-" + secrets.token_urlsafe(16)
    session_id = create_session(code, date.today().isoformat())
    return {"id": session_id, "code": code, "session_date": date.today().isoformat()}


@app.get("/api/sessions")
def api_list_sessions(_=Depends(require_teacher)):
    with db_connection() as conn:
        rows = conn.execute("SELECT id, session_date FROM sessions ORDER BY id DESC").fetchall()
    return [{"id": r["id"], "session_date": r["session_date"]} for r in rows]


@app.get("/api/sessions/{session_id}/qr.png")
def api_session_qr(session_id: int, _=Depends(require_teacher)):
    session = get_session_by_id(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="الجلسة غير موجودة")
    return Response(content=make_qr_png(session["name"]), media_type="image/png")


@app.get("/api/sessions/{session_id}/code")
def api_session_code(session_id: int, _=Depends(require_teacher)):
    session = get_session_by_id(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="الجلسة غير موجودة")
    return {"id": session["id"], "code": session["name"], "session_date": session["session_date"]}


def _attendance_split(session_id):
    present = [dict(r) for r in get_session_attendance(session_id)]
    present_numbers = {str(r.get("student_number")) for r in present}
    absent = [
        dict(s) for s in list_students() if str(s["student_number"]) not in present_numbers
    ]
    return present, absent


@app.get("/api/sessions/{session_id}/attendance")
def api_attendance(session_id: int, _=Depends(require_teacher)):
    if get_session_by_id(session_id) is None:
        raise HTTPException(status_code=404, detail="الجلسة غير موجودة")
    present, absent = _attendance_split(session_id)
    return {"present": present, "absent": absent, "total": len(present) + len(absent)}


@app.get("/api/sessions/{session_id}/attendance.csv")
def api_attendance_csv(session_id: int, _=Depends(require_teacher)):
    session = get_session_by_id(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="الجلسة غير موجودة")
    present, absent = _attendance_split(session_id)
    rows = [[p.get("student_number"), p.get("name", ""), "حاضر"] for p in present]
    rows += [[a.get("student_number"), a.get("name", ""), "غائب"] for a in absent]
    return csv_response(
        f"attendance_session_{session_id}.csv",
        ["الرقم الجامعي", "الاسم", "الحالة"],
        rows,
    )


# ===========================================================================
# تسجيل الحضور - للطالب (بدون دخول)
# ===========================================================================
class AttendanceIn(BaseModel):
    code: str = Field(min_length=1)
    student_number: str = Field(min_length=1)


@app.post("/api/attendance")
def api_mark_attendance(body: AttendanceIn):
    code = body.code.strip()
    student_number = norm(body.student_number)
    if not code or not student_number:
        return {"status": "missing", "message": "أدخل رمز الجلسة والرقم الجامعي."}
    session = get_session_by_code(code)
    if session is None:
        return {"status": "bad_code", "message": "رمز الجلسة غير صحيح أو غير مسجل."}
    result = mark_attendance(session["id"], student_number)
    messages = {
        "ok": "تم تسجيل الحضور بنجاح.",
        "duplicate": "هذا الطالب مسجّل مسبقاً في هذه الجلسة.",
        "no_student": "الرقم الجامعي غير موجود في قاعدة بيانات الطلاب.",
    }
    status = result if result in messages else "no_session"
    return {"status": status, "message": messages.get(result, "الجلسة غير موجودة.")}


# ===========================================================================
# رفع التقارير - الطالب يرفع، المدرّس يعرض
# ===========================================================================
MAX_UPLOAD = 10 * 1024 * 1024
ALLOWED = {
    ".pdf": "application/pdf",
    ".doc": "application/msword",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".ppt": "application/vnd.ms-powerpoint",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".txt": "text/plain; charset=utf-8",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
}
SIGNATURES = {
    ".pdf": (b"%PDF",),
    ".png": (b"\x89PNG",),
    ".jpg": (b"\xff\xd8",),
    ".jpeg": (b"\xff\xd8",),
    ".docx": (b"PK",),
    ".pptx": (b"PK",),
    ".doc": (b"\xd0\xcf\x11\xe0",),
    ".ppt": (b"\xd0\xcf\x11\xe0",),
}


@app.post("/api/reports")
async def api_upload_report(
    student_number: str = Form(...),
    title: str = Form(...),
    file: UploadFile = File(...),
):
    sn = norm(student_number)
    title = title.strip()[:120]
    if not sn or not title:
        raise HTTPException(status_code=400, detail="أدخل الرقم الجامعي وعنوان التقرير.")
    if not store.student_exists(sn):
        return {"status": "no_student", "message": "الرقم الجامعي غير موجود في قاعدة بيانات الطلاب."}
    ext = Path(file.filename or "").suffix.lower()
    if ext not in ALLOWED:
        raise HTTPException(status_code=400, detail="نوع الملف غير مسموح. المسموح: PDF, Word, PowerPoint, TXT, PNG, JPG.")
    data = await file.read(MAX_UPLOAD + 1)
    if not data:
        raise HTTPException(status_code=400, detail="الملف فارغ.")
    if len(data) > MAX_UPLOAD:
        raise HTTPException(status_code=413, detail="حجم الملف أكبر من 10 ميغابايت.")
    sigs = SIGNATURES.get(ext)
    if sigs and not data.startswith(sigs):
        raise HTTPException(status_code=400, detail="محتوى الملف لا يطابق امتداده.")
    stored = secrets.token_hex(16) + ext
    (UPLOAD_DIR / stored).write_bytes(data)
    store.add_report(sn, title, Path(file.filename).name[:150], stored, len(data))
    return {"status": "ok", "message": "تم رفع التقرير بنجاح وسيطّلع عليه المدرّس."}


@app.get("/api/reports")
def api_list_reports(status: str = "", _=Depends(require_teacher)):
    return store.list_reports(status or None)


@app.get("/api/reports/{rid}/file")
def api_report_file(rid: int, download: int = 0, _=Depends(require_teacher)):
    r = store.get_report(rid)
    if r is None or not (UPLOAD_DIR / r["stored_name"]).exists():
        raise HTTPException(status_code=404, detail="الملف غير موجود")
    ext = Path(r["stored_name"]).suffix.lower()
    inline = ext in (".pdf", ".png", ".jpg", ".jpeg") and not download
    return FileResponse(
        UPLOAD_DIR / r["stored_name"],
        media_type=ALLOWED.get(ext, "application/octet-stream"),
        filename=r["original_name"],
        content_disposition_type="inline" if inline else "attachment",
        headers={"X-Content-Type-Options": "nosniff"},
    )


class ReportPatch(BaseModel):
    status: str | None = None
    note: str | None = None


@app.patch("/api/reports/{rid}")
def api_patch_report(rid: int, body: ReportPatch, _=Depends(require_teacher)):
    if store.get_report(rid) is None:
        raise HTTPException(status_code=404, detail="التقرير غير موجود")
    store.update_report(rid, body.status, body.note)
    return {"ok": True}


@app.delete("/api/reports/{rid}")
def api_delete_report(rid: int, _=Depends(require_teacher)):
    r = store.delete_report(rid)
    if r is None:
        raise HTTPException(status_code=404, detail="التقرير غير موجود")
    try:
        (UPLOAD_DIR / r["stored_name"]).unlink(missing_ok=True)
    except OSError:
        pass
    return {"ok": True}


# ===========================================================================
# الطلاب
# ===========================================================================
@app.get("/api/students")
def api_students(_=Depends(require_teacher)):
    return store.all_students()


class ProfileIn(BaseModel):
    gender: str = ""
    track: str = ""
    stage: str = ""
    studytime: int = Field(default=2, ge=1, le=4)
    failures: int = Field(default=0, ge=0, le=4)


@app.put("/api/students/{sn}")
def api_save_profile(sn: str, body: ProfileIn, _=Depends(require_teacher)):
    sn = norm(sn)
    if not store.student_exists(sn):
        raise HTTPException(status_code=404, detail="الطالب غير موجود")
    store.save_profile(sn, body.gender, body.track, body.stage, body.studytime, body.failures)
    return {"ok": True}


class NewStudent(BaseModel):
    student_number: str = Field(min_length=1)
    name: str = Field(min_length=1)
    gender: str = ""
    track: str = ""
    stage: str = ""


@app.post("/api/students")
def api_add_student(body: NewStudent, _=Depends(require_teacher)):
    sn = norm(body.student_number)
    ok, message = store.add_student(sn, body.name.strip())
    if ok:
        store.save_profile(sn, body.gender, body.track, body.stage)
    return {"ok": ok, "message": message}


@app.post("/api/students/import")
async def api_import_students(file: UploadFile = File(...), _=Depends(require_teacher)):
    raw = await file.read(2 * 1024 * 1024)
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1256", errors="replace")  # ملفات Excel العربية القديمة
    return store.import_students_csv(text)


def _features_for(sn, rows_cache=None):
    rows = rows_cache if rows_cache is not None else build_rows()[0]
    for r in rows:
        if r["student_number"] == sn:
            return r
    return None


@app.get("/api/students/{sn}/features")
def api_student_features(sn: str, _=Depends(require_teacher)):
    sn = norm(sn)
    row = _features_for(sn)
    if row is None:
        raise HTTPException(status_code=404, detail="الطالب غير موجود")
    return row


# ===========================================================================
# الدرجات
# ===========================================================================
@app.get("/api/subjects")
def api_subjects(_=Depends(require_teacher)):
    return store.list_subjects()


@app.get("/api/grades")
def api_get_grades(subject: str, term: int, _=Depends(require_teacher)):
    return store.get_grades(subject.strip(), term)


class GradeEntry(BaseModel):
    student_number: str
    score: float | None = None


class GradesIn(BaseModel):
    subject: str = Field(min_length=1, max_length=60)
    term: int = Field(ge=1, le=2)
    max_score: float = Field(gt=0, le=1000)
    entries: list[GradeEntry]


@app.post("/api/grades")
def api_save_grades(body: GradesIn, _=Depends(require_teacher)):
    valid = {s["student_number"] for s in store.all_students()}
    entries = []
    for e in body.entries:
        sn = norm(e.student_number)
        if sn not in valid:
            continue
        if e.score is not None and not (0 <= e.score <= body.max_score):
            raise HTTPException(status_code=400, detail=f"الدرجة {e.score} خارج المدى (0 – {body.max_score}) للطالب {sn}.")
        entries.append((sn, e.score))
    saved, deleted = store.save_grades(body.subject.strip(), body.term, body.max_score, entries)
    return {"saved": saved, "deleted": deleted}


@app.get("/api/grades.csv")
def api_grades_csv(_=Depends(require_teacher)):
    return csv_response(
        "grades.csv",
        ["الرقم الجامعي", "الاسم", "المادة", "الفترة", "الدرجة", "الدرجة العظمى", "آخر تحديث"],
        store.grades_csv_rows(),
    )


# ===========================================================================
# التحليلات والذكاء الاصطناعي
# ===========================================================================
def risk_level(p):
    if p is None:
        return None
    return "high" if p >= 0.6 else ("mid" if p >= 0.3 else "low")


def build_rows():
    """يبني صفاً لكل طالب: الدرجات + الغياب + تقدير الخطر. يرجع (الصفوف، الجلسات، خطأ النموذج)."""
    students = store.all_students()
    with db_connection() as conn:
        sessions = conn.execute("SELECT id, session_date FROM sessions ORDER BY id").fetchall()
    total_sessions = len(sessions)
    attended = Counter()
    per_session = []
    for s in sessions:
        nums = {str(r["student_number"]) for r in get_session_attendance(s["id"])}
        attended.update(nums)
        per_session.append(
            {"id": s["id"], "date": s["session_date"], "present": len(nums), "total": len(students)}
        )

    avgs = store.grade_averages()
    module, model_error = get_model()
    rows = []
    for st in students:
        sn = st["student_number"]
        a = attended.get(sn, 0)
        absences = min(100, max(0, total_sessions - a))
        g1, g2 = avgs.get((sn, 1)), avgs.get((sn, 2))
        row = {
            **st,
            "g1": None if g1 is None else round(g1, 1),
            "g2": None if g2 is None else round(g2, 1),
            "absences": absences,
            "attendance_rate": (a / total_sessions) if total_sessions else None,
            "probability": None,
            "at_risk": None,
            "level": None,
            "reasons": [],
        }
        if module is not None and g1 is not None and g2 is not None:
            args = (
                st["studytime"],
                st["failures"],
                absences,
                int(round(min(20, max(0, g1)))),
                int(round(min(20, max(0, g2)))),
            )
            try:
                prob = float(module.risk_score(*args))
                row["probability"] = round(prob, 4)
                row["at_risk"] = str(module.predict_student(*args)) == "At Risk"
                row["level"] = risk_level(prob)
            except Exception as exc:
                model_error = model_error or f"{type(exc).__name__}: {exc}"
        # ملاحظات وصفية بسيطة (ليست تفسيراً للنموذج)
        if g2 is not None and g2 < 10:
            row["reasons"].append("درجة الفترة الثانية منخفضة")
        if g1 is not None and g2 is not None and g2 < g1 - 1:
            row["reasons"].append("تراجع عن الفترة الأولى")
        if total_sessions >= 3 and row["attendance_rate"] is not None and row["attendance_rate"] < 0.75:
            row["reasons"].append("نسبة حضور منخفضة")
        if st["failures"] > 0:
            row["reasons"].append("رسوب سابق")
        rows.append(row)
    return rows, per_session, model_error


def _group_stats(rows, key):
    groups = {}
    for r in rows:
        label = (r.get(key) or "").strip() or "غير محدد"
        groups.setdefault(label, []).append(r)
    out = []
    for label, members in groups.items():
        assessed = [m for m in members if m["probability"] is not None]
        grades = [(m["g1"] + m["g2"]) / 2 for m in members if m["g1"] is not None and m["g2"] is not None]
        rates = [m["attendance_rate"] for m in members if m["attendance_rate"] is not None]
        out.append(
            {
                "group": label,
                "students": len(members),
                "assessed": len(assessed),
                "at_risk": sum(1 for m in assessed if m["at_risk"]),
                "at_risk_pct": (sum(1 for m in assessed if m["at_risk"]) / len(assessed)) if assessed else None,
                "avg_probability": (sum(m["probability"] for m in assessed) / len(assessed)) if assessed else None,
                "avg_grade": (sum(grades) / len(grades)) if grades else None,
                "avg_attendance": (sum(rates) / len(rates)) if rates else None,
            }
        )
    out.sort(key=lambda g: g["group"])
    return out


@app.get("/api/analytics")
def api_analytics(group_by: str = "track", _=Depends(require_teacher)):
    if group_by not in ("gender", "track", "stage"):
        raise HTTPException(status_code=400, detail="تصنيف غير مدعوم")
    rows, per_session, model_error = build_rows()
    assessed = [r for r in rows if r["probability"] is not None]
    graded = [r for r in rows if r["g1"] is not None and r["g2"] is not None]
    partial = [r for r in rows if (r["g1"] is None) != (r["g2"] is None)]
    no_grades = [r for r in rows if r["g1"] is None and r["g2"] is None]
    session_rates = [s["present"] / s["total"] for s in per_session if s["total"]]
    levels = Counter(r["level"] for r in assessed)
    follow = sorted(assessed, key=lambda r: r["probability"], reverse=True)[:15]
    return {
        "group_by": group_by,
        "kpis": {
            "students": len(rows),
            "sessions": len(per_session),
            "avg_attendance": (sum(session_rates) / len(session_rates)) if session_rates else None,
            "avg_grade": (sum((r["g1"] + r["g2"]) / 2 for r in graded) / len(graded)) if graded else None,
            "assessed": len(assessed),
            "at_risk": sum(1 for r in assessed if r["at_risk"]),
        },
        "groups": _group_stats(rows, group_by),
        "levels": {
            "low": levels.get("low", 0),
            "mid": levels.get("mid", 0),
            "high": levels.get("high", 0),
            "unassessed": len(rows) - len(assessed),
        },
        "followup": follow,
        "sessions": per_session[-12:],
        "subjects": store.subject_averages(),
        "completeness": {"no_grades": len(no_grades), "partial": len(partial)},
        "model_error": model_error,
    }


@app.get("/api/model-status")
def api_model_status(_=Depends(require_teacher)):
    module, err = get_model()
    return {"ready": module is not None, "error": err}


class PredictIn(BaseModel):
    studytime: int = Field(ge=1, le=4)
    failures: int = Field(ge=0, le=4)
    absences: int = Field(ge=0, le=100)
    g1: int = Field(ge=0, le=20)
    g2: int = Field(ge=0, le=20)


@app.post("/api/predict")
def api_predict(body: PredictIn, _=Depends(require_teacher)):
    module = require_model()
    args = (body.studytime, body.failures, body.absences, body.g1, body.g2)
    try:
        prediction = module.predict_student(*args)
        probability = float(module.risk_score(*args))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"حدث خطأ أثناء التنبؤ: {type(exc).__name__}: {exc}")
    return {"prediction": str(prediction), "at_risk": str(prediction) == "At Risk", "probability": probability}


@app.get("/api/importance")
def api_importance(_=Depends(require_teacher)):
    module = require_model()
    try:
        return normalize_importance(module.feature_importance())
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"تعذّر قراءة أهمية المؤشرات: {type(exc).__name__}: {exc}")


# ===========================================================================
# التشغيل
# ===========================================================================
def ensure_cert(ip):
    """ينشئ شهادة HTTPS ذاتية التوقيع (تكفي للشبكة المحلية)."""
    CERT_DIR.mkdir(exist_ok=True)
    cert, key, stamp = CERT_DIR / "cert.pem", CERT_DIR / "key.pem", CERT_DIR / "ip.txt"
    if cert.exists() and key.exists() and stamp.exists() and stamp.read_text() == ip:
        return str(cert), str(key)
    from datetime import datetime, timedelta, timezone
    import ipaddress
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID

    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "EduTrack AI")])
    now = datetime.now(timezone.utc)
    san = [x509.DNSName("localhost"), x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]
    try:
        san.append(x509.IPAddress(ipaddress.ip_address(ip)))
    except ValueError:
        pass
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name).issuer_name(name).public_key(private.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=825))
        .add_extension(x509.SubjectAlternativeName(san), critical=False)
        .sign(private, hashes.SHA256())
    )
    cert.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    key.write_bytes(
        private.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.TraditionalOpenSSL,
            serialization.NoEncryption(),
        )
    )
    stamp.write_text(ip)
    return str(cert), str(key)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--https", action="store_true", help="تشغيل مشفّر (لكاميرا الجوال)")
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", 8000)))
    parser.add_argument("--set-password", action="store_true", help="تغيير كلمة مرور المدرّس")
    args = parser.parse_args()

    if args.set_password:
        set_password_cli()
        return

    ip = local_ip()
    RUNTIME["port"] = args.port
    kwargs = {}
    if args.https:
        try:
            cert, key = ensure_cert(ip)
        except ImportError:
            print("\nلتشغيل https ثبّت المكتبة:   pip install cryptography\n")
            return
        kwargs = {"ssl_certfile": cert, "ssl_keyfile": key}
        RUNTIME["scheme"] = "https"

    scheme = RUNTIME["scheme"]
    print("\n  EduTrack AI يعمل الآن")
    print(f"  على هذا الجهاز :  {scheme}://localhost:{args.port}")
    print(f"  على الجوال     :  {scheme}://{ip}:{args.port}   (نفس شبكة الواي فاي)")
    if args.https:
        print("  ملاحظة: سيعرض الجوال تحذير أمان، اختر «متابعة/Advanced ثم Proceed».")
    print()
    uvicorn.run(app, host="0.0.0.0", port=args.port, **kwargs)


if __name__ == "__main__":
    main()
