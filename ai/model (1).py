import joblib
import pandas as pd

# تحميل النموذج المدرّب مرة واحدة
model = joblib.load("student_model.pkl")

FEATURES = ['studytime', 'failures', 'absences', 'G1', 'G2']

def predict_student(studytime, failures, absences, G1, G2):
    student = pd.DataFrame(
        [[studytime, failures, absences, G1, G2]],
        columns=FEATURES
    )
    prediction = model.predict(student)[0]   # 0 = لم يجتز ، 1 = اجتاز
    return "At Risk" if prediction == 0 else "Low Risk"
