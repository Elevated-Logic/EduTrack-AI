"""
database.py
قاعدة بيانات بسيطة (SQLite) لتخزين بيانات الطلاب والحضور.
"""

import os
import sqlite3
from datetime import datetime

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "school.db")

SAMPLE_STUDENTS = [
    ("1001", "أحمد محمد"),
    ("1002", "فاطمة علي"),
    ("1003", "عمر خالد"),
    ("1004", "مريم حسن"),
    ("1005", "يوسف إبراهيم"),
    ("1006", "نورة سعد"),
    ("1007", "عبدالله ناصر"),
    ("1008", "سارة أحمد"),
]


def get_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    """إنشاء الجداول إن لم تكن موجودة."""
    with get_connection() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS students (
                id             INTEGER PRIMARY KEY AUTOINCREMENT,
                student_number TEXT NOT NULL UNIQUE,
                name           TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sessions (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                name         TEXT NOT NULL,
                session_date TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS attendance (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id INTEGER NOT NULL REFERENCES sessions(id),
                student_id INTEGER NOT NULL REFERENCES students(id),
                marked_at  TEXT NOT NULL,
                UNIQUE (session_id, student_id)  -- يمنع التسجيل المكرر
            );
            """
        )


def add_student(student_number, name):
    """إضافة طالب. ترجع False إذا كان الرقم موجودًا مسبقًا."""
    try:
        with get_connection() as conn:
            conn.execute(
                "INSERT INTO students (student_number, name) VALUES (?, ?)",
                (student_number, name),
            )
        return True
    except sqlite3.IntegrityError:
        return False


def seed_sample_students():
    for number, name in SAMPLE_STUDENTS:
        add_student(number, name)


def list_students():
    """عرض قائمة الطلاب."""
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT id, student_number, name FROM students ORDER BY id"
        ).fetchall()
    return [dict(r) for r in rows]


def create_session(name, session_date=None):
    """إنشاء جلسة جديدة وإرجاع رقمها."""
    session_date = session_date or datetime.now().strftime("%Y-%m-%d")
    with get_connection() as conn:
        cur = conn.execute(
            "INSERT INTO sessions (name, session_date) VALUES (?, ?)",
            (name, session_date),
        )
        return cur.lastrowid


def mark_attendance(session_id, student_number):
    """
    تسجيل حضور طالب في جلسة.
    النتيجة: "ok" تم التسجيل | "duplicate" مسجّل مسبقًا
             "no_student" الطالب غير موجود | "no_session" الجلسة غير موجودة
    """
    with get_connection() as conn:
        student = conn.execute(
            "SELECT id FROM students WHERE student_number = ?", (student_number,)
        ).fetchone()
        if student is None:
            return "no_student"

        session = conn.execute(
            "SELECT id FROM sessions WHERE id = ?", (session_id,)
        ).fetchone()
        if session is None:
            return "no_session"

        try:
            conn.execute(
                "INSERT INTO attendance (session_id, student_id, marked_at) "
                "VALUES (?, ?, ?)",
                (session_id, student["id"], datetime.now().isoformat(timespec="seconds")),
            )
            return "ok"
        except sqlite3.IntegrityError:
            return "duplicate"


def get_session_attendance(session_id):
    """عرض الحاضرين في جلسة معيّنة."""
    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT s.student_number, s.name, a.marked_at
            FROM attendance a
            JOIN students s ON s.id = a.student_id
            WHERE a.session_id = ?
            ORDER BY a.marked_at
            """,
            (session_id,),
        ).fetchall()
    return [dict(r) for r in rows]


if __name__ == "__main__":
    init_db()
    seed_sample_students()
    print(f"تم تجهيز قاعدة البيانات: {DB_PATH}\n")

    print("قائمة الطلاب:")
    for st in list_students():
        print(f"  {st['student_number']} - {st['name']}")

    # اختبار سريع: تسجيل حضور ومحاولة تسجيل مكررة
    sid = create_session("جلسة تجريبية")
    print("\nاختبار الحضور:")
    print("  أول تسجيل للطالب 1001   ->", mark_attendance(sid, "1001"))
    print("  تسجيل مكرر للطالب 1001  ->", mark_attendance(sid, "1001"))
    print("  طالب غير موجود 9999     ->", mark_attendance(sid, "9999"))
