"""
store.py - جداول إضافية تُحفظ في نفس قاعدة بياناتك (SQLite) بدون المساس بجداولك القديمة:
  - student_profiles : الجنس / الفرع الدراسي / المرحلة / وقت الدراسة / الرسوب
  - grades           : درجات الطلاب لكل مادة وفترة
  - reports          : التقارير التي يرفعها الطلاب
"""
import csv
import io
import sqlite3
from datetime import datetime

from database import DB_PATH, list_students

GENDERS = ("ذكر", "أنثى")
TRACKS = ("علمي", "أدبي", "مهني", "أخرى")


def _conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _now():
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def init_extra():
    with _conn() as c:
        c.executescript(
            """
            CREATE TABLE IF NOT EXISTS student_profiles(
                student_number TEXT PRIMARY KEY,
                gender   TEXT NOT NULL DEFAULT '',
                track    TEXT NOT NULL DEFAULT '',
                stage    TEXT NOT NULL DEFAULT '',
                studytime INTEGER NOT NULL DEFAULT 2,
                failures  INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS grades(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                student_number TEXT NOT NULL,
                subject TEXT NOT NULL,
                term INTEGER NOT NULL,
                score REAL NOT NULL,
                max_score REAL NOT NULL DEFAULT 20,
                updated_at TEXT NOT NULL,
                UNIQUE(student_number, subject, term)
            );
            CREATE TABLE IF NOT EXISTS reports(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                student_number TEXT NOT NULL,
                title TEXT NOT NULL,
                original_name TEXT NOT NULL,
                stored_name TEXT NOT NULL,
                size INTEGER NOT NULL,
                uploaded_at TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'new',
                note TEXT NOT NULL DEFAULT ''
            );
            """
        )


# ---------------------------------------------------------------------------
# الطلاب وملفاتهم
# ---------------------------------------------------------------------------
def all_students():
    with _conn() as c:
        profiles = {r["student_number"]: dict(r) for r in c.execute("SELECT * FROM student_profiles")}
    out = []
    for s in list_students():
        s = dict(s)
        sn = str(s.get("student_number"))
        p = profiles.get(sn, {})
        out.append(
            {
                "student_number": sn,
                "name": s.get("name") or "",
                "gender": p.get("gender", ""),
                "track": p.get("track", ""),
                "stage": p.get("stage", ""),
                "studytime": p.get("studytime", 2) or 2,
                "failures": p.get("failures", 0) or 0,
            }
        )
    return out


def student_by_number(sn):
    for s in all_students():
        if s["student_number"] == sn:
            return s
    return None


def student_exists(sn):
    return student_by_number(sn) is not None


def _clean_gender(v):
    v = (v or "").strip()
    low = v.lower()
    if low in ("ذكر", "male", "m", "ولد"):
        return "ذكر"
    if low in ("أنثى", "انثى", "female", "f", "بنت"):
        return "أنثى"
    return ""


def save_profile(sn, gender="", track="", stage="", studytime=2, failures=0):
    studytime = min(4, max(1, int(studytime or 2)))
    failures = min(4, max(0, int(failures or 0)))
    with _conn() as c:
        c.execute(
            """INSERT INTO student_profiles(student_number, gender, track, stage, studytime, failures)
               VALUES(?,?,?,?,?,?)
               ON CONFLICT(student_number) DO UPDATE SET
                 gender=excluded.gender, track=excluded.track, stage=excluded.stage,
                 studytime=excluded.studytime, failures=excluded.failures""",
            (sn, _clean_gender(gender), (track or "").strip()[:30], (stage or "").strip()[:30], studytime, failures),
        )


def add_student(sn, name):
    """يضيف طالباً جديداً إلى جدول الطلاب الأصلي. يرجع (نجح؟، رسالة)."""
    try:
        with _conn() as c:
            c.execute("INSERT INTO students (student_number, name) VALUES (?, ?)", (sn, name))
        return True, "تمت إضافة الطالب."
    except sqlite3.IntegrityError:
        return False, "الرقم الجامعي موجود مسبقاً."
    except Exception as exc:  # جدول الطلاب عندك قد يحتوي أعمدة إضافية إلزامية
        return False, f"تعذّرت الإضافة ({type(exc).__name__}: {exc})"


_ALIASES = {
    "student_number": ("student_number", "id", "number", "الرقم الجامعي", "الرقم"),
    "name": ("name", "الاسم"),
    "gender": ("gender", "sex", "الجنس"),
    "track": ("track", "الفرع", "التخصص", "الدراسة", "نوع الدراسة"),
    "stage": ("stage", "المرحلة", "الصف", "grade_level"),
}


def import_students_csv(text):
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        return {"added": 0, "updated": 0, "errors": ["الملف فارغ"]}
    cols = {}
    for key, names in _ALIASES.items():
        for f in reader.fieldnames:
            if f and f.strip().lower() in [n.lower() for n in names]:
                cols[key] = f
                break
    if "student_number" not in cols:
        return {"added": 0, "updated": 0, "errors": ["لم أجد عمود الرقم الجامعي (student_number)"]}

    existing = {s["student_number"] for s in all_students()}
    added = updated = 0
    errors = []
    for i, row in enumerate(reader, start=2):
        sn = (row.get(cols["student_number"]) or "").strip()
        if not sn:
            continue
        name = (row.get(cols.get("name", ""), "") or "").strip()
        if sn not in existing:
            ok, msg = add_student(sn, name or sn)
            if not ok:
                errors.append(f"سطر {i}: {msg}")
                continue
            existing.add(sn)
            added += 1
        else:
            updated += 1
        cur = student_by_number(sn) or {}
        save_profile(
            sn,
            row.get(cols.get("gender", ""), "") or cur.get("gender", ""),
            row.get(cols.get("track", ""), "") or cur.get("track", ""),
            row.get(cols.get("stage", ""), "") or cur.get("stage", ""),
            cur.get("studytime", 2),
            cur.get("failures", 0),
        )
    return {"added": added, "updated": updated, "errors": errors[:10]}


# ---------------------------------------------------------------------------
# الدرجات
# ---------------------------------------------------------------------------
def list_subjects():
    with _conn() as c:
        return [r["subject"] for r in c.execute("SELECT DISTINCT subject FROM grades ORDER BY subject")]


def get_grades(subject, term):
    with _conn() as c:
        rows = c.execute(
            "SELECT student_number, score, max_score FROM grades WHERE subject=? AND term=?",
            (subject, term),
        ).fetchall()
    max_score = rows[0]["max_score"] if rows else 20
    return {"max_score": max_score, "entries": {r["student_number"]: r["score"] for r in rows}}


def save_grades(subject, term, max_score, entries):
    saved = deleted = 0
    with _conn() as c:
        for sn, score in entries:
            if score is None:
                cur = c.execute(
                    "DELETE FROM grades WHERE student_number=? AND subject=? AND term=?",
                    (sn, subject, term),
                )
                deleted += cur.rowcount
            else:
                c.execute(
                    """INSERT INTO grades(student_number, subject, term, score, max_score, updated_at)
                       VALUES(?,?,?,?,?,?)
                       ON CONFLICT(student_number, subject, term) DO UPDATE SET
                         score=excluded.score, max_score=excluded.max_score, updated_at=excluded.updated_at""",
                    (sn, subject, term, score, max_score, _now()),
                )
                saved += 1
    return saved, deleted


def grade_averages():
    """متوسط درجات كل طالب لكل فترة، محوّلاً إلى مقياس 20: {(رقم، فترة): متوسط}"""
    with _conn() as c:
        rows = c.execute(
            "SELECT student_number, term, AVG(score * 20.0 / max_score) AS a FROM grades GROUP BY student_number, term"
        ).fetchall()
    return {(r["student_number"], r["term"]): r["a"] for r in rows}


def subject_averages():
    with _conn() as c:
        rows = c.execute(
            """SELECT subject, term, AVG(score * 100.0 / max_score) AS pct, COUNT(*) AS n
               FROM grades GROUP BY subject, term ORDER BY subject, term"""
        ).fetchall()
    return [dict(r) for r in rows]


def grades_csv_rows():
    with _conn() as c:
        rows = c.execute(
            "SELECT student_number, subject, term, score, max_score, updated_at FROM grades ORDER BY subject, term, student_number"
        ).fetchall()
    names = {s["student_number"]: s["name"] for s in all_students()}
    return [
        [r["student_number"], names.get(r["student_number"], ""), r["subject"], r["term"], r["score"], r["max_score"], r["updated_at"]]
        for r in rows
    ]


# ---------------------------------------------------------------------------
# التقارير
# ---------------------------------------------------------------------------
def add_report(sn, title, original_name, stored_name, size):
    with _conn() as c:
        cur = c.execute(
            "INSERT INTO reports(student_number, title, original_name, stored_name, size, uploaded_at) VALUES(?,?,?,?,?,?)",
            (sn, title, original_name, stored_name, size, _now()),
        )
        return cur.lastrowid


def list_reports(status=None):
    sql = "SELECT * FROM reports"
    args = ()
    if status in ("new", "reviewed"):
        sql += " WHERE status=?"
        args = (status,)
    sql += " ORDER BY id DESC"
    with _conn() as c:
        rows = [dict(r) for r in c.execute(sql, args)]
    names = {s["student_number"]: s["name"] for s in all_students()}
    for r in rows:
        r["student_name"] = names.get(r["student_number"], "")
        r.pop("stored_name", None)
    return rows


def get_report(rid):
    with _conn() as c:
        r = c.execute("SELECT * FROM reports WHERE id=?", (rid,)).fetchone()
    return dict(r) if r else None


def update_report(rid, status=None, note=None):
    with _conn() as c:
        if status in ("new", "reviewed"):
            c.execute("UPDATE reports SET status=? WHERE id=?", (status, rid))
        if note is not None:
            c.execute("UPDATE reports SET note=? WHERE id=?", (note[:500], rid))


def delete_report(rid):
    r = get_report(rid)
    if r:
        with _conn() as c:
            c.execute("DELETE FROM reports WHERE id=?", (rid,))
    return r
