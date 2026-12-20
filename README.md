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
- مخطط PostgreSQL وقيود سلامة البيانات، مع لقطات لتكلفة المخزون التاريخية على سطر فاتورة المبيعات والمرتجع.
- خدمات دورة المرتجع: الفحص، الحساب، الاعتماد، الترحيل، رصيد العميل والمورد، الاستخدام/التسوية والاسترداد الجزئي.
- واجهات REST محمية بمصادقة Django Session للمستخدم المسجل.
- واجهة React عربية RTL للوحة الرئيسية، سجل المرتجعات وطابور الفحص، الأرصدة، سياسات الاستهلاك مع الإدخال اليدوي، واستعلام المخزون وحركاته وتقارير المرتجعات مع تصفية حسب الفرع.
- قيود PostgreSQL تمنع تعديل أو حذف حركات الأرصدة والمخزون وسجل التدقيق، وتجمّد نتائج الحساب بعد اكتمالها.
- حزمة تشغيل Docker Compose وسكربتات Windows للبدء والإيقاف والنسخ الاحتياطي والاستعادة وتصدير/استيراد الصور.
- تكلفة مخزون مرتجع المبيعات لا تُفترض ولا تُسجل بصفر؛ يلزم إدخال تكلفة تاريخية موثوقة قبل ترحيل المرتجع.

## حالة التحقق
- GitHub Actions run رقم 139 نجح على commit `3f19a58a533b73ee14ea748deb6b9f441aeaa25d`: اختبارات PostgreSQL، وبناء React/TypeScript، وفحص صياغة PowerShell، والتحقق من Docker Compose، وبناء صور التشغيل الأوفلاين.
- حزمة Offline النهائية تم إنشاؤها والتحقق من سلامة ZIP ووجود صور Backend/Frontend/PostgreSQL 16 وملف .env.example، وعدم وجود .env أو ملفات cache.
- لم يتم بعد اختبار التثبيت الفعلي على Windows أو التشغيل على شبكة الشركة أو الاستعادة من نسخة احتياطية.
- الفواتير القديمة التي لا تحتوي على تكلفة مخزون تاريخية موثوقة تحتاج معالجة بيانات قبل ترحيل مرتجعاتها.
- لا تستخدم النسخة في الإنتاج قبل إكمال اختبارات Windows/LAN والاستعادة الفعلية والتحقق من تكلفة الفواتير التاريخية.

## تشغيل Windows

1. انسخ `.env.example` إلى `.env`.
2. عيّن `DJANGO_SECRET_KEY` عشوائيًا وفريدًا بطول 50 حرفًا على الأقل.
3. عيّن `POSTGRES_PASSWORD` فريدًا بطول 20 حرفًا على الأقل.
4. أضف عنوان IP أو اسم خادم LAN إلى `DJANGO_ALLOWED_HOSTS`؛ لا تستخدم `*`.
5. شغّل `./scripts/start-windows.ps1` في PowerShell.
6. أنشئ حساب المشغّل باستخدام `./scripts/create-admin-windows.ps1`.
7. افتح `http://localhost:8080`، ومن جهاز آخر `http://SERVER-IP:8080`.

## بناء حزمة Offline

بعد نجاح تشغيل CI الذي ينشئ الحزمة، نزّل Artifact باسم `aht-rms-offline-bundle` من قسم Artifacts في GitHub Actions، أو ابنِ الحزمة من جهاز متصل بالإنترنت بتشغيل `./scripts/export-images-windows.ps1`. انسخ مجلد `offline-bundle` بالكامل إلى السيرفر غير المتصل، ثم شغّل `./scripts/import-images-windows.ps1` من داخله. أنشئ `.env` محليًا ولا تنقل أسرار جهاز البناء. ملف الصور لا يتضمن بيانات الشركة أو المرفقات؛ انقل النسخ الاحتياطية منفصلة.

## API
جميع المسارات التالية تتطلب جلسة دخول Django:
- `GET /api/dashboard/`
- `GET /api/stock/` و`GET /api/stock/movements/`
- `GET /api/reports/returns/?date_from=YYYY-MM-DD&date_to=YYYY-MM-DD`
- `GET /api/lookups/?kind=branches|warehouses|customers|suppliers|items`
- `GET /api/invoices/?type=sales|purchase&number=...`
- `GET, POST /api/consumption-policies/`
- `GET, POST /api/returns/`
- `GET /api/returns/{id}/`
- `POST /api/returns/{id}/inspect|calculate|approve|post/`
- `GET, POST /api/customers/{id}/credit/`
- `GET, POST /api/suppliers/{id}/credit/`

## روابط المشروع
- GitHub: https://github.com/devopsoffical-coder/AHT-RMS
- تعليمات النشر المحلي: `docs/architecture/WINDOWS_OFFLINE_INSTALL.md`
- معمارية التشغيل دون إنترنت: `docs/architecture/OFFLINE_DEPLOYMENT.md`
- حالة الجاهزية: `docs/RELEASE_READINESS.md`
