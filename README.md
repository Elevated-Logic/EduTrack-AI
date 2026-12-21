# 🎓 EduTrack AI

منصة لمتابعة الطلاب: **الحضور بـ QR** + **الدرجات** + **تقارير الطلاب** + **تحليلات حسب الفئة** + **إنذار أكاديمي مبكر بالذكاء الاصطناعي**.

Student tracking platform: QR attendance, grades, report uploads, group analytics, and an ML early-warning model.

## التقنيات المستخدمة (Tech stack)

| الجزء | التقنية |
|---|---|
| الخادم (Backend) | **Python + FastAPI** (يعمل بواسطة Uvicorn) |
| الواجهة (Frontend) | **HTML + CSS + JavaScript** (بدون مكتبات ثقيلة) |
| قراءة QR بالكاميرا | **jsQR** (داخل المتصفح) |
| إنشاء رموز QR | **qrcode** (Python) |
| قاعدة البيانات | **SQLite** |
| الذكاء الاصطناعي | **scikit-learn** (نموذج مدرّب `student_model.pkl`) |

## المزايا
- المدرّس: إنشاء جلسة محاضرة + QR، متابعة الحاضرين مباشرة، إدخال الدرجات، إدارة الطلاب (استيراد CSV)، عرض تقارير الطلاب، تحليلات، وتقدير الخطر.
- الطالب: تسجيل الحضور بمسح QR، ورفع تقرير.
- تصدير الحضور والدرجات إلى Excel.
- حماية منطقة المدرّس بكلمة مرور.

## التشغيل
```bash
python -m venv .venv
.venv\Scripts\activate          # على ويندوز
pip install -r requirements.txt
python server.py
```
ثم افتح http://localhost:8000

عند أول تشغيل تظهر **كلمة مرور المدرّس** في الشاشة (مرة واحدة). لتغييرها: `python server.py --set-password`

### على الجوال
- الجوال والكمبيوتر على نفس شبكة الواي فاي، وافتح العنوان الذي يطبعه الخادم (مثل `http://192.168.x.x:8000`).
- لتشغيل **الكاميرا** على الجوال يلزم https: `python server.py --https` (سيعرض المتصفح تحذيراً، اختر المتابعة).
- إن لم يفتح الموقع: اسمح للمنفذ في جدار حماية ويندوز (cmd كمسؤول):
  `netsh advfirewall firewall add rule name="EduTrack" dir=in action=allow protocol=TCP localport=8000`

## ملفات المشروع
- `server.py` الخادم · `store.py` جداول الدرجات والتقارير · `database.py` قاعدة الطلاب والحضور
- `model.py` + `student_model.pkl` نموذج الإنذار المبكر · `web/` الواجهة

## تنبيهات
- نموذج أولي: لا يثبت QR وحده وجود الطالب في القاعة، ولا تُتخذ قرارات أكاديمية تلقائية بناءً على النموذج.
- التحليل حسب الجنس أو الفرع وصفي ولا يثبت علاقة سببية.
- لا ترفع قاعدة البيانات (`*.db`) أو ملفات `uploads/` إلى GitHub لأنها بيانات طلاب حقيقية.

## النشر على الإنترنت (رابط يفتحه الجميع)

### الطريقة 1: Render (رابط دائم ومجاني)
1. ارفع المشروع إلى GitHub (يجب أن يحتوي `render.yaml` و`.python-version` و`requirements.txt` و`student_model.pkl`).
2. في render.com: **New ← Blueprint** ← اختر المستودع. (أو **New ← Web Service** وأدخل الأوامر أدناه يدوياً.)
3. أدخل المتغيرات عند الطلب:
   - `EDUTRACK_TEACHER_PASSWORD` = كلمة مرور المدرّس التي تختارها
   - `EDUTRACK_DEMO_HINT` = (اختياري) نص يظهر في صفحة الدخول، مثل: `كلمة المرور التجريبية: ....`
4. بعد انتهاء البناء يظهر رابط `https://....onrender.com`، وهو https فتعمل الكاميرا على الجوال.

إعدادات يدوية (إن لم تستخدم Blueprint):
- Build Command: `pip install -r requirements.txt`
- Start Command: `uvicorn server:app --host 0.0.0.0 --port $PORT --proxy-headers --forwarded-allow-ips='*'`
- Environment: `EDUTRACK_DEMO=1` و `EDUTRACK_TEACHER_PASSWORD=...`

ملاحظات الخطة المجانية:
- الخدمة تنام بعد 15 دقيقة بلا زيارات، وأول فتح بعدها يستغرق نحو دقيقة. افتح الرابط قبل العرض.
- الملفات المحلية (قاعدة SQLite والتقارير المرفوعة) **تُمسح** عند كل إعادة تشغيل. لذلك `EDUTRACK_DEMO=1` يملأ الموقع ببيانات **وهمية** تلقائياً عند كل تشغيل. لا تستخدم الوضع التجريبي مع بيانات حقيقية.
- للاستخدام الفعلي ببيانات حقيقية تحتاج قرصاً دائماً أو قاعدة بيانات خارجية.

### الطريقة 2: رابط مؤقت فوري من جهازك (Cloudflare Tunnel)
1. شغّل الموقع: `python server.py`
2. ثبّت `cloudflared` (من صفحة التحميل في موقع Cloudflare) ثم في cmd ثانٍ:
   `cloudflared tunnel --url http://localhost:8000`
3. يعرض رابطاً `https://....trycloudflare.com` يفتحه أي شخص ما دام جهازك والأمر شغّالين.
   الرابط يتغير في كل مرة، وهو للتجربة فقط. أي شخص يملك الرابط يصل للموقع، فاحتفظ بكلمة مرور المدرّس سرّية.
