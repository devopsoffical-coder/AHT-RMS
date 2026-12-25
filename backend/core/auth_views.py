import json

from django.contrib.auth import authenticate, get_user_model, login, logout
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import connection, transaction
from django.http import JsonResponse
from django.views.decorators.csrf import ensure_csrf_cookie, csrf_protect
from django.views.decorators.http import require_GET, require_POST


@require_GET
@ensure_csrf_cookie
def csrf_cookie(request):
    return JsonResponse({"detail": "CSRF cookie set"})


@require_GET
def setup_status(request):
    User = get_user_model()
    required = not User.objects.exists()
    company = None
    if not required:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT company_name, tax_number, phone, address, currency_code "
                "FROM company_profile WHERE id = 1"
            )
            row = cursor.fetchone()
        if row:
            company = {
                "name": row[0], "tax_number": row[1], "phone": row[2],
                "address": row[3], "currency_code": row[4],
            }
    return JsonResponse({"setup_required": required, "company": company})


@require_POST
@csrf_protect
def initial_setup(request):
    try:
        payload = json.loads(request.body or "{}")
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JsonResponse({"error": "بيانات الإعداد الأولي غير صالحة."}, status=400)
    if not isinstance(payload, dict):
        return JsonResponse({"error": "بيانات الإعداد الأولي غير صالحة."}, status=400)

    company_name = str(payload.get("company_name", "")).strip()
    username = str(payload.get("username", "")).strip()
    password = payload.get("password", "")
    password_confirm = payload.get("password_confirm", "")
    first_name = str(payload.get("first_name", "")).strip()
    phone = str(payload.get("phone", "")).strip()
    tax_number = str(payload.get("tax_number", "")).strip()
    address = str(payload.get("address", "")).strip()

    if not company_name or not username or not first_name:
        return JsonResponse({"error": "اسم الشركة واسم المستخدم والاسم الكامل حقول مطلوبة."}, status=400)
    if not isinstance(password, str) or len(password) < 14 or password != password_confirm:
        return JsonResponse({"error": "كلمة المرور يجب ألا تقل عن 14 حرفًا، ويجب أن يتطابق تأكيدها."}, status=400)

    User = get_user_model()
    try:
        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_xact_lock(hashtext('aht-rms-first-run-setup'))")
            if User.objects.exists():
                return JsonResponse({"error": "تم إعداد النظام بالفعل. لا يمكن إنشاء مستخدم أول مرة مرة أخرى."}, status=409)
            user = User(username=username, first_name=first_name, is_staff=True, is_superuser=True, is_active=True)
            validate_password(password, user=user)
            user.set_password(password)
            user.save()
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO company_profile
                      (id, company_name, tax_number, phone, address, currency_code, updated_at)
                    VALUES (1, %s, %s, %s, %s, 'EGP', now())
                    ON CONFLICT (id) DO UPDATE SET
                      company_name = EXCLUDED.company_name,
                      tax_number = EXCLUDED.tax_number,
                      phone = EXCLUDED.phone,
                      address = EXCLUDED.address,
                      currency_code = 'EGP',
                      updated_at = now()
                    """,
                    [company_name, tax_number or None, phone or None, address or None],
                )
    except ValidationError as exc:
        return JsonResponse({"error": " ".join(exc.messages)}, status=400)
    except Exception:
        return JsonResponse({"error": "تعذر إتمام الإعداد الأولي. راجع سجلات الخادم."}, status=500)

    login(request, user)
    return JsonResponse({
        "authenticated": True,
        "setup_completed": True,
        "user": {"id": user.pk, "username": user.get_username(), "first_name": user.first_name},
    }, status=201)


@require_GET
def current_user(request):
    user = request.user
    if not user.is_authenticated:
        return JsonResponse({"authenticated": False}, status=401)
    return JsonResponse({
        "authenticated": True,
        "user": {
            "id": user.pk,
            "username": user.get_username(),
            "first_name": user.first_name,
            "last_name": user.last_name,
            "is_superuser": user.is_superuser,
            "groups": list(user.groups.values_list("name", flat=True)),
            "permissions": sorted(user.get_all_permissions()),
        },
    })


@require_POST
@csrf_protect
def login_view(request):
    try:
        payload = json.loads(request.body or "{}")
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JsonResponse({"error": "بيانات تسجيل الدخول غير صالحة."}, status=400)

    if not isinstance(payload, dict):
        return JsonResponse({"error": "بيانات تسجيل الدخول غير صالحة."}, status=400)

    username = str(payload.get("username", "")).strip()
    password = payload.get("password", "")
    if not username or not isinstance(password, str) or not password:
        return JsonResponse({"error": "أدخل اسم المستخدم وكلمة المرور."}, status=400)

    user = authenticate(request, username=username, password=password)
    if user is None:
        return JsonResponse({"error": "اسم المستخدم أو كلمة المرور غير صحيحة."}, status=401)

    login(request, user)
    return JsonResponse({
        "authenticated": True,
        "user": {
            "id": user.pk,
            "username": user.get_username(),
            "first_name": user.first_name,
            "last_name": user.last_name,
        },
    })


@require_POST
@csrf_protect
def logout_view(request):
    logout(request)
    return JsonResponse({"authenticated": False})
