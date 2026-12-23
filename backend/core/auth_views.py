import json

from django.contrib.auth import authenticate, login, logout
from django.http import JsonResponse
from django.views.decorators.csrf import ensure_csrf_cookie, csrf_protect
from django.views.decorators.http import require_GET, require_POST


@require_GET
@ensure_csrf_cookie
def csrf_cookie(request):
    return JsonResponse({"detail": "CSRF cookie set"})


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
