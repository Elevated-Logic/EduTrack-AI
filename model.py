from pathlib import Path
import joblib
import pandas as pd

# يحمّل النموذج من نفس مجلد هذا الملف، فيشتغل من أي مكان
model = joblib.load(Path(__file__).parent / "student_model.pkl")

FEATURES = ['studytime', 'failures', 'absences', 'G1', 'G2']

def _to_frame(studytime, failures, absences, G1, G2):
    return pd.DataFrame([[studytime, failures, absences, G1, G2]], columns=FEATURES)

def predict_student(studytime, failures, absences, G1, G2):
    """ترجع At Risk أو Low Risk"""
    prediction = model.predict(_to_frame(studytime, failures, absences, G1, G2))[0]
    return "At Risk" if prediction == 0 else "Low Risk"

def risk_score(studytime, failures, absences, G1, G2):
    """ترجع احتمال الخطر كرقم بين 0 و1 (مثلاً 0.82 = 82%)"""
    frame = _to_frame(studytime, failures, absences, G1, G2)
    fail_index = list(model.classes_).index(0)
    return float(model.predict_proba(frame)[0][fail_index])

def feature_importance():
    """ترجع أهمية كل عمود للنموذج، تنفع للرسم البياني"""
    return dict(zip(FEATURES, model.feature_importances_))
