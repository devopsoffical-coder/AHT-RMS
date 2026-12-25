import json

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_http_methods

from .models import AuditLog


def _admin_required(request):
    return request.user.is_authenticated and request.user.is_superuser


def _payload(request):
    try:
        value = json.loads(request.body or "{}")
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


def _permission_data(permission):
    return {
        "id": permission.pk,
        "app_label": permission.content_type.app_label,
        "model": permission.content_type.model,
        "codename": permission.codename,
        "name": permission.name,
    }


@require_http_methods(["GET", "POST"])
@csrf_protect
def user_collection(request):
    if not _admin_required(request):
        return JsonResponse({"error": "هذه الشاشة متاحة لمدير النظام فقط."}, status=403)
    User = get_user_model()
    if request.method == "GET":
        users = User.objects.prefetch_related("groups").order_by("username")
        return JsonResponse({"users": [{
            "id": user.pk, "username": user.get_username(),
            "first_name": user.first_name, "last_name": user.last_name,
            "email": user.email, "is_active": user.is_active,
            "is_superuser": user.is_superuser,
            "role_id": user.groups.first().pk if user.groups.exists() else None,
            "role_name": user.groups.first().name if user.groups.exists() else ("مدير النظام" if user.is_superuser else "بدون دور"),
            "last_login": user.last_login.isoformat() if user.last_login else None,
        } for user in users]})
    data = _payload(request)
    if data is None:
        return JsonResponse({"error": "صيغة البيانات غير صحيحة."}, status=400)
    username = str(data.get("username", "")).strip()
    first_name = str(data.get("first_name", "")).strip()
    password = data.get("password", "")
    role_id = data.get("role_id")
    if not username or not first_name or not isinstance(password, str) or len(password) < 14:
        return JsonResponse({"error": "اسم المستخدم والاسم الكامل وكلمة المرور (14 حرفًا على الأقل) مطلوبة."}, status=400)
    if User.objects.filter(username=username).exists():
        return JsonResponse({"error": "اسم المستخدم مستخدم بالفعل."}, status=409)
    try:
        with transaction.atomic():
            user = User(username=username, first_name=first_name,
                        last_name=str(data.get("last_name", "")).strip(),
                        email=str(data.get("email", "")).strip(), is_active=True,
                        is_staff=False, is_superuser=False)
            validate_password(password, user=user)
            user.set_password(password)
            user.save()
            group = None
            if role_id:
                group = Group.objects.get(pk=int(role_id))
                user.groups.add(group)
            AuditLog.objects.create(
                entity_type="user", entity_id=user.pk, action="created",
                details={"username": user.username, "role_id": group.pk if group else None,
                         "actor_id": request.user.pk},
            )
    except Group.DoesNotExist:
        return JsonResponse({"error": "الدور المحدد غير موجود."}, status=400)
    except (ValueError, TypeError):
        return JsonResponse({"error": "رقم الدور غير صحيح."}, status=400)
    except ValidationError as exc:
        return JsonResponse({"error": " ".join(exc.messages)}, status=400)
    return JsonResponse({"id": user.pk, "username": user.username}, status=201)


@require_http_methods(["PATCH"])
@csrf_protect
def user_detail(request, user_id):
    if not _admin_required(request):
        return JsonResponse({"error": "هذه الشاشة متاحة لمدير النظام فقط."}, status=403)
    User = get_user_model()
    try:
        user = User.objects.get(pk=user_id)
    except User.DoesNotExist:
        return JsonResponse({"error": "المستخدم غير موجود."}, status=404)
    if user.is_superuser:
        return JsonResponse({"error": "لا يمكن تعديل حساب مدير النظام الرئيسي من هذه الشاشة."}, status=400)
    data = _payload(request)
    if data is None:
        return JsonResponse({"error": "صيغة البيانات غير صحيحة."}, status=400)
    try:
        with transaction.atomic():
            if "first_name" in data:
                first_name = str(data["first_name"]).strip()
                if not first_name:
                    return JsonResponse({"error": "الاسم الكامل مطلوب."}, status=400)
                user.first_name = first_name
            if "last_name" in data:
                user.last_name = str(data["last_name"]).strip()
            if "email" in data:
                user.email = str(data["email"]).strip()
            if "is_active" in data:
                if not isinstance(data["is_active"], bool):
                    return JsonResponse({"error": "حالة المستخدم غير صحيحة."}, status=400)
                user.is_active = data["is_active"]
            if "password" in data:
                password = data["password"]
                if not isinstance(password, str) or len(password) < 14:
                    return JsonResponse({"error": "كلمة المرور يجب ألا تقل عن 14 حرفًا."}, status=400)
                validate_password(password, user=user)
                user.set_password(password)
            target_group = None
            if "role_id" in data and data["role_id"] not in (None, ""):
                target_group = Group.objects.get(pk=int(data["role_id"]))
            user.save()
            if "role_id" in data:
                if target_group is None:
                    user.groups.clear()
                else:
                    user.groups.set([target_group])
            AuditLog.objects.create(
                entity_type="user", entity_id=user.pk, action="updated",
                details={"username": user.username, "changed_fields": sorted(data.keys()),
                         "actor_id": request.user.pk},
            )
    except ValidationError as exc:
        return JsonResponse({"error": " ".join(exc.messages)}, status=400)
    except (Group.DoesNotExist, ValueError, TypeError):
        return JsonResponse({"error": "الدور المحدد غير صحيح."}, status=400)
    return JsonResponse({"updated": True})


@require_http_methods(["GET", "POST"])
@csrf_protect
def role_collection(request):
    if not _admin_required(request):
        return JsonResponse({"error": "إدارة الأدوار متاحة لمدير النظام فقط."}, status=403)
    if request.method == "GET":
        groups = Group.objects.prefetch_related("permissions__content_type").order_by("name")
        permissions = Permission.objects.filter(content_type__app_label="core").select_related("content_type").order_by("content_type__model", "codename")
        return JsonResponse({
            "roles": [{"id": group.pk, "name": group.name,
                       "permission_ids": list(group.permissions.values_list("id", flat=True)),
                       "user_count": group.user_set.count()} for group in groups],
            "permissions": [_permission_data(permission) for permission in permissions],
        })
    data = _payload(request)
    if data is None:
        return JsonResponse({"error": "صيغة البيانات غير صحيحة."}, status=400)
    name = str(data.get("name", "")).strip()
    if not name:
        return JsonResponse({"error": "اسم الدور مطلوب."}, status=400)
    permission_ids = data.get("permission_ids", [])
    if not isinstance(permission_ids, list) or any(not isinstance(value, int) or isinstance(value, bool) for value in permission_ids):
        return JsonResponse({"error": "قائمة الصلاحيات غير صحيحة."}, status=400)
    valid_permissions = Permission.objects.filter(pk__in=permission_ids, content_type__app_label="core")
    if valid_permissions.count() != len(set(permission_ids)):
        return JsonResponse({"error": "تحتوي قائمة الصلاحيات على صلاحيات غير مسموح بها."}, status=400)
    group_id = data.get("id")
    if group_id:
        try:
            group = Group.objects.get(pk=int(group_id))
        except (Group.DoesNotExist, ValueError, TypeError):
            return JsonResponse({"error": "الدور غير موجود."}, status=404)
        if Group.objects.exclude(pk=group.pk).filter(name=name).exists():
            return JsonResponse({"error": "اسم الدور مستخدم بالفعل."}, status=409)
        group.name = name
        group.save(update_fields=["name"])
    else:
        if Group.objects.filter(name=name).exists():
            return JsonResponse({"error": "اسم الدور مستخدم بالفعل."}, status=409)
        group = Group.objects.create(name=name)
    group.permissions.set(valid_permissions)
    AuditLog.objects.create(
        entity_type="role", entity_id=group.pk, action="updated" if group_id else "created",
        details={"name": group.name, "permission_ids": sorted(valid_permissions.values_list("id", flat=True)),
                 "actor_id": request.user.pk},
    )
    return JsonResponse({"id": group.pk, "name": group.name}, status=200 if group_id else 201)
