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
- لوحة React عربية RTL متصلة بالـAPI، تعرض مؤشرات فعلية، وسجل المرتجعات، وإنشاء طلب مرتجع من فاتورة مرحلة، وفحص المقبول/المرفوض، والحساب والاعتماد والترحيل.\n- شاشة لإدارة سياسات الاستهلاك ذات 12 شريحة، مع إصدارات مؤرخة تحفظ السياسات السابقة وتستخدم السياسة السارية بتاريخ الفاتورة الأصلية.
- API للبيانات المرجعية، والبحث في الفواتير، ورصيد العميل، مع منع تجاوز الكميات المرتجعة.
- GitHub Actions يشغّل اختبارات PostgreSQL واختبارات API، ثم يبني واجهة React/TypeScript.

## حالة التحقق
- نجح GitHub Actions run رقم 16 في اختبارات Backend الأصلية على PostgreSQL 16.
- أضيفت اختبارات تكامل لواجهات REST واختبار بناء TypeScript/React إلى CI؛ انتظر نتيجة التشغيل الأحدث قبل اعتبار هذه الإضافات متحققة.
- لم يتم بعد اختبار التثبيت الفعلي على Windows أو التشغيل على شبكة الشركة أو الاستعادة من نسخة احتياطية.
- إدارة سياسات الاستهلاك، دفتر أرصدة الموردين، وتكلفة مخزون مرتجع المبيعات تحتاج استكمالًا قبل الإنتاج.
- لا تستخدم النسخة في الإنتاج قبل نجاح كل اختبارات CI والتشغيل الفعلي وتجربة الاستعادة.

## تشغيل التطوير على Windows
1. ثبّت Docker Desktop مع WSL 2.
2. انسخ `.env.example` إلى `.env` وغيّر كلمة مرور PostgreSQL و`DJANGO_SECRET_KEY`.
3. شغّل `./scripts/start-windows.ps1` في PowerShell؛ الحاوية تنفذ Django migrations عند بدء التشغيل.
4. شغّل `./scripts/create-admin-windows.ps1` لإنشاء حساب المشغّل المحلي.
5. سجّل الدخول من `http://localhost:8080/admin/` ثم افتح `http://localhost:8080`.
6. افتح `http://localhost:8080/api/health/` لفحص اتصال قاعدة البيانات.

من جهاز آخر على الشبكة: `http://SERVER-IP:8080`. اسمح بالمنفذ من شبكة المكتب الموثوقة فقط، ولا تفتح PostgreSQL 5432 لأجهزة المستخدمين.

## API
جميع المسارات التالية تتطلب جلسة دخول Django:
- `GET /api/dashboard/`
- `GET /api/lookups/?kind=branches|warehouses|customers|suppliers|items`
- `GET /api/invoices/?type=sales|purchase&number=...`\n- `GET, POST /api/consumption-policies/`
- `GET, POST /api/returns/`
- `GET /api/returns/{id}/`
- `POST /api/returns/{id}/inspect|calculate|approve|post/`
- `GET, POST /api/customers/{id}/credit/`

## روابط المشروع
- GitHub: https://github.com/devopsoffical-coder/AHT-RMS
- تعليمات النشر المحلي: `docs/architecture/WINDOWS_OFFLINE_INSTALL.md`
- معمارية التشغيل دون إنترنت: `docs/architecture/OFFLINE_DEPLOYMENT.md`
