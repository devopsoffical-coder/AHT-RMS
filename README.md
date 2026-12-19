# AHT RMS — AHT Returns Management System

نظام محلي مستقل لإدارة مرتجعات المبيعات والمشتريات، فحص الكميات، احتساب الاستهلاك، وإدارة رصيد العميل.

## القرارات المعتمدة
- تطبيق ويب محلي على شبكة الشركة، بواجهة عربية RTL.
- PostgreSQL + Django REST Framework + React/TypeScript + Nginx + Docker Compose.
- لا يعتمد التشغيل اليومي على Vercel أو Supabase أو خدمات سحابية.
- سياسة الاستهلاك 12 شريحة شهرية؛ كل شريحة نسبة أو مبلغ ثابت، وبعد 12 شهرًا إدخال يدوي بسبب.
- يتم فحص كل كمية إلى مقبول/مرفوض، ويمكن قبول جزء ورفض جزء من نفس الصنف.
- الرصيد الناتج عن المرتجع يضاف لحساب العميل، ويمكن استخدامه أو استرداده جزئيًا.
- تحفظ نتيجة الاستهلاك وقت الحساب ولا تتغير بتعديل سياسة الصنف لاحقًا.

## ما تم تنفيذه في المستودع
- مخطط PostgreSQL الأساسي والتكميلي مع قيود سلامة وتحقق من الفواتير الأصلية.
- نماذج Django غير المدارة، مع SQL كمصدر إنشاء الجداول.
- خدمات دورة المرتجع: الفحص، الحساب، الاعتماد، الترحيل، رصيد العميل، الاستخدام والاسترداد الجزئي.
- واجهات REST محمية بمصادقة Django Session للمستخدم المسجل.
- API للوحة التحكم، البيانات المرجعية، البحث في الفواتير، إنشاء وعرض المرتجعات، إجراءات الفحص والحساب والاعتماد والترحيل، ورصيد العميل.
- اختبارات PostgreSQL تعمل عبر GitHub Actions.

## حالة التحقق
- نجح GitHub Actions run رقم 16 في اختبارات Backend على PostgreSQL 16.
- نجاح الاختبارات لا يعني أن التطبيق اختُبر بعد على جهاز Windows أو على شبكة الشركة.
- الواجهة الأمامية وربطها الكامل بالـAPI، إدارة سياسات الاستهلاك، دفتر موردين، واختبارات تثبيت واستعادة النسخ الاحتياطية ما زالت مراحل لاحقة.
- لا تستخدم النسخة في الإنتاج قبل إكمال الاختبارات التشغيلية، إعداد كلمة مرور قوية، إنشاء حساب مشغل، وتجربة الاستعادة.

## تشغيل التطوير على Windows
1. ثبّت Docker Desktop مع WSL 2.
2. انسخ `.env.example` إلى `.env` وغيّر كلمات المرور والمفتاح السري.
3. شغّل `./scripts/start-windows.ps1` في PowerShell.
4. افتح `http://localhost:8080/admin/` وسجّل الدخول بحساب Django superuser بعد إنشائه.
5. افتح `http://localhost:8080/api/health/` لفحص اتصال قاعدة البيانات.

من جهاز آخر على الشبكة: `http://SERVER-IP:8080`. اسمح بالمنفذ من شبكة المكتب الموثوقة فقط، ولا تفتح PostgreSQL 5432 لأجهزة المستخدمين.

## API
جميع المسارات التالية تتطلب جلسة دخول Django:
- `GET /api/dashboard/`
- `GET /api/lookups/?kind=branches|warehouses|customers|suppliers|items`
- `GET /api/invoices/?type=sales|purchase&number=...`
- `GET, POST /api/returns/`
- `GET /api/returns/{id}/`
- `POST /api/returns/{id}/inspect|calculate|approve|post/`
- `GET, POST /api/customers/{id}/credit/`

## روابط المشروع
- GitHub: https://github.com/devopsoffical-coder/AHT-RMS
- تعليمات النشر المحلي: `docs/architecture/WINDOWS_OFFLINE_INSTALL.md`
- معمارية التشغيل دون إنترنت: `docs/architecture/OFFLINE_DEPLOYMENT.md`
