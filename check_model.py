"""
check_model.py  -  يفحص ملف الموديل student_model.pkl ويخبرك سبب الخطأ.

التشغيل (من نفس مجلد المشروع):
    python check_model.py
"""
import pickle
import re
import sys
from pathlib import Path

MODEL_FILE = Path("student_model.pkl")


def installed_sklearn_version():
    try:
        import sklearn
        return sklearn.__version__
    except Exception:
        return None


def version_saved_in_file(path):
    """يقرأ نسخة scikit-learn المكتوبة داخل الملف بدون فتح الموديل نفسه."""
    data = path.read_bytes()
    found = re.findall(rb"_sklearn_version.{0,12}?(\d+\.\d+(?:\.\d+)?)", data, flags=re.S)
    return found[0].decode() if found else None


def main():
    print("=" * 60)
    print("Python version        :", sys.version.split()[0])
    installed = installed_sklearn_version()
    print("scikit-learn المثبتة  :", installed or "غير مثبتة")

    if not MODEL_FILE.exists():
        print(f"\n[!] الملف {MODEL_FILE} غير موجود في هذا المجلد.")
        print("    شغّل السكربت من نفس مجلد app.py، أو انسخ الملف إليه.")
        return

    saved = version_saved_in_file(MODEL_FILE)
    print("النسخة التي دُرّب بها  :", saved or "لم أستطع تحديدها")
    print("=" * 60)

    try:
        with open(MODEL_FILE, "rb") as f:
            pickle.load(f)
        if saved and installed and saved != installed:
            print("\n[تحذير] الموديل فُتح لكن النسخ مختلفة، والنتائج قد تكون خاطئة.")
            print(f"    الأفضل: pip install scikit-learn=={saved}")
        else:
            print("\n[OK] الموديل يُفتح بنجاح. المشكلة ليست في الملف نفسه.")
            print("     أرسل لي ملف model.py لأفحصه.")
    except Exception as exc:
        print(f"\n[X] فشل فتح الموديل: {type(exc).__name__}: {exc}")
        if saved and installed and saved != installed:
            print("\nالسبب: النسخة المثبتة عندك تختلف عن نسخة التدريب.")
            print("الحل الأول (الأسرع) - ثبّت نفس النسخة:")
            print(f"    pip install scikit-learn=={saved}")
            print("\nلو فشل التثبيت (نسخة قديمة لا تناسب بايثون عندك)،")
            print("الحل الثاني: إعادة تدريب الموديل على جهازك. أرسل لي model.py وملف البيانات.")
        else:
            print("\nأرسل لي هذا الناتج كاملاً مع ملف model.py.")


if __name__ == "__main__":
    main()
