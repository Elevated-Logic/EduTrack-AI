"""
demo.py - بيانات تجريبية وهمية للعرض (تعمل فقط عند EDUTRACK_DEMO=1).
لا تُستخدم أبداً مع قاعدة بيانات حقيقية.
"""
import random
import secrets
from datetime import date, timedelta

import store
from database import create_session, mark_attendance

NAMES = [
    ("علي أحمد", "ذكر"), ("سارة حسن", "أنثى"), ("محمد كريم", "ذكر"), ("زينب علي", "أنثى"),
    ("حيدر نبيل", "ذكر"), ("نور الهدى", "أنثى"), ("كرار جاسم", "ذكر"), ("مريم صلاح", "أنثى"),
    ("حسين رائد", "ذكر"), ("فاطمة جواد", "أنثى"), ("مصطفى عادل", "ذكر"), ("رقية سعد", "أنثى"),
    ("عباس ماجد", "ذكر"), ("ملاك فاضل", "أنثى"), ("يوسف باسم", "ذكر"), ("هدى طارق", "أنثى"),
    ("أحمد وليد", "ذكر"), ("آية قاسم", "أنثى"), ("جعفر منير", "ذكر"), ("تبارك حامد", "أنثى"),
]
SUBJECTS = ["الرياضيات", "الفيزياء", "اللغة العربية", "اللغة الإنجليزية"]
TRACKS = ["علمي", "علمي", "مهني", "أدبي", "مهني"]


def seed():
    """يملأ الموقع ببيانات وهمية إذا كان فارغاً من الدرجات. يرجع True إذا زرع بيانات."""
    if store.list_subjects():
        return False
    rng = random.Random(2026)

    for i, (name, _) in enumerate(NAMES):
        if len(store.all_students()) >= 20:
            break
        store.add_student(str(2001 + i), name)
    students = store.all_students()
    if not students:
        return False

    genders = dict(NAMES)
    ability = {}
    for i, s in enumerate(students):
        sn = s["student_number"]
        track = TRACKS[i % len(TRACKS)]
        a = rng.gauss(13.5, 3.2) + (1.0 if track == "علمي" else 0) - (2.5 if track == "مهني" else 0)
        studytime = min(4, max(1, round(a / 5)))
        failures = 1 if (a < 9 and rng.random() < 0.7) else 0
        store.save_profile(sn, genders.get(s["name"], "ذكر" if i % 2 == 0 else "أنثى"), track, "السادس", studytime, failures)
        ability[sn] = a

    for subject in SUBJECTS:
        for term in (1, 2):
            entries = []
            for sn, a in ability.items():
                trend = rng.gauss(-0.3 if a < 11 else 0.2, 1.2) if term == 2 else 0
                value = max(0, min(20, a + rng.gauss(0, 1.5) + trend))
                entries.append((sn, round(value / 20 * 100)))
            store.save_grades(subject, term, 100, entries)

    for k in range(6):
        day = (date.today() - timedelta(days=(6 - k) * 2)).isoformat()
        sid = create_session(f"EDU-DEMO-{k + 1}-{secrets.token_hex(4)}", day)
        for sn, a in ability.items():
            if rng.random() < min(0.97, max(0.35, 0.45 + a / 30)):
                mark_attendance(sid, sn)
    return True
