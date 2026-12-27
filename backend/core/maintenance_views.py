import fcntl
import json
import logging
import os
import re
import subprocess
import sys
import uuid
from pathlib import Path

from django.contrib.auth.decorators import login_required
from django.core.management.base import CommandError
from django.http import FileResponse, JsonResponse
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_GET, require_POST

from .management.commands.rms_maintenance import sha256_file, verified_backup


BACKUP_DIR = Path(os.getenv("RMS_BACKUP_DIR", "/backups")).resolve()
JOB_DIR = BACKUP_DIR / "jobs"
logger = logging.getLogger(__name__)


def acquire_maintenance_lock():
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    fd = os.open(BACKUP_DIR / '.maintenance.lock', os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BaseException:
        os.close(fd)
        raise
    return fd



def _admin(request):
    return request.user.is_authenticated and request.user.is_superuser


@login_required
@require_GET
def maintenance_backups(request):
    if not _admin(request):
        return JsonResponse({"error": "هذه الوظيفة متاحة لمدير النظام فقط."}, status=403)
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    rows = []
    for path in BACKUP_DIR.glob("*.json"):
        if not re.fullmatch(r"[0-9]{8}-[0-9]{6}-[a-f0-9]{8}\.json", path.name):
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                continue
            if (
                data.get("id") != path.stem
                or data.get("format") != "postgres-custom"
                or data.get("verified") is not True
                or not isinstance(data.get("created_at"), str)
                or not data["created_at"]
                or not re.fullmatch(r"[a-f0-9]{64}", str(data.get("sha256", "")))
                or not isinstance(data.get("size_bytes"), int)
                or data.get("size_bytes", 0) <= 0
            ):
                continue
            filename = data.get("file")
            if not isinstance(filename, str) or filename != f"{path.stem}.dump":
                continue
            dump_path = (BACKUP_DIR / filename).resolve()
            if dump_path.parent != BACKUP_DIR or not dump_path.is_file():
                continue
            if dump_path.stat().st_size != data["size_bytes"]:
                continue
            if sha256_file(dump_path) != data["sha256"]:
                continue
            if data.get('media_file') is not None:
                media_path = BACKUP_DIR / (path.stem + '.media.tar.gz')
                if (data['media_file'] != media_path.name or not media_path.is_file()
                        or media_path.stat().st_size != data.get('media_size_bytes')
                        or sha256_file(media_path) != data.get('media_sha256')):
                    continue
            rows.append(data)
        except (OSError, ValueError, TypeError):
            continue
    rows.sort(key=lambda row: row.get("created_at", ""), reverse=True)
    return JsonResponse({"backups": rows[:200], "recovery_required": (BACKUP_DIR / ".restore-pending").is_file()})


@require_GET
def maintenance_job(request, job_id):
    if not _admin(request):
        return JsonResponse({"error": "هذه الوظيفة متاحة لمدير النظام فقط."}, status=403)
    if not re.fullmatch(r"[a-f0-9]{32}", job_id):
        return JsonResponse({"error": "معرف المهمة غير صالح."}, status=400)
    path = JOB_DIR / f"{job_id}.json"
    if not path.is_file():
        return JsonResponse({"error": "المهمة غير موجودة."}, status=404)
    try:
        return JsonResponse(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return JsonResponse({"error": "تعذر قراءة حالة المهمة."}, status=500)


@login_required
@csrf_protect
@require_POST
def maintenance_start(request):
    if not _admin(request):
        return JsonResponse({"error": "هذه الوظيفة متاحة لمدير النظام فقط."}, status=403)
    try:
        payload = json.loads(request.body or "{}")
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JsonResponse({"error": "الطلب غير صالح."}, status=400)
    action = payload.get("action") if isinstance(payload, dict) else None
    if action not in ("backup", "reset", "restore", "recover"):
        return JsonResponse({"error": "نوع العملية غير مدعوم."}, status=400)
    if action == "recover" and payload.get("confirmation") != "استعادة نسخة الأمان":
        return JsonResponse({"error": "اكتب عبارة التأكيد المطلوبة حرفيًا."}, status=400)
    if action == "reset" and payload.get("confirmation") != "إعادة ضبط البرنامج":
        return JsonResponse({"error": "اكتب عبارة التأكيد المطلوبة حرفيًا."}, status=400)
    if action == "restore" and not re.fullmatch(r"[0-9]{8}-[0-9]{6}-[a-f0-9]{8}", str(payload.get("backup_id", ""))):
        return JsonResponse({"error": "اختر نسخة احتياطية صحيحة."}, status=400)

    JOB_DIR.mkdir(parents=True, exist_ok=True)
    pending = (BACKUP_DIR / ".restore-pending").is_file()
    if pending != (action == "recover"):
        return JsonResponse({"error": "حالة الاستعادة المعلقة لا تسمح بهذه العملية."}, status=409)
    # A single lock prevents overlapping destructive operations.
    lock_path = BACKUP_DIR / ".maintenance.lock"
    try:
        fd = acquire_maintenance_lock()
    except BlockingIOError:
        return JsonResponse({"error": "هناك عملية صيانة أخرى قيد التنفيذ."}, status=409)
    except OSError:
        logger.exception("Failed to acquire maintenance lock")
        return JsonResponse({"error": "تعذر حجز عملية الصيانة."}, status=500)
    job_id = uuid.uuid4().hex
    job_path = JOB_DIR / f"{job_id}.json"
    args = [sys.executable, "manage.py", "rms_maintenance", action, "--job-id", job_id]
    if action == "restore":
        args.extend(["--backup-id", payload["backup_id"]])
    try:
        # Publish a complete JSON document before starting the worker.
        temp_path = JOB_DIR / f"{job_id}.tmp"
        temp_path.write_text(json.dumps({
            "job_id": job_id, "action": action, "status": "queued",
            "message": "تم إرسال العملية إلى الخادم."
        }, ensure_ascii=False), encoding="utf-8")
        temp_path.replace(job_path)
        subprocess.Popen(args, cwd=Path(__file__).resolve().parents[1], start_new_session=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, pass_fds=(fd,))
    except (OSError, ValueError):
        logger.exception("Failed to start maintenance job %s", job_id)
        os.close(fd)
        job_path.unlink(missing_ok=True)
        (JOB_DIR / f"{job_id}.tmp").unlink(missing_ok=True)
        return JsonResponse({"error": "تعذر بدء عملية الصيانة. راجع إعدادات مجلد النسخ وسجل الخادم."}, status=500)
    os.close(fd)
    return JsonResponse({"job_id": job_id, "status": "queued"}, status=202)


@login_required
@require_GET
def maintenance_download(request, backup_id):
    if not _admin(request):
        return JsonResponse({"error": "هذه الوظيفة متاحة لمدير النظام فقط."}, status=403)
    try:
        manifest, dump_path = verified_backup(backup_id)
    except CommandError as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    except OSError:
        logger.exception("Failed to download backup %s", backup_id)
        return JsonResponse({"error": "تعذر قراءة ملف النسخة."}, status=500)
    response = FileResponse(dump_path.open("rb"), as_attachment=True, filename=f"AHT-RMS-{backup_id}.dump")
    response["X-Content-Type-Options"] = "nosniff"
    return response


@login_required
@require_GET
def maintenance_media_download(request, backup_id):
    if not _admin(request):
        return JsonResponse({"error": "هذه الوظيفة متاحة لمدير النظام فقط."}, status=403)
    try:
        manifest, _ = verified_backup(backup_id)
        if not manifest.get("media_file"):
            return JsonResponse({"error": "هذه النسخة لا تحتوي على المرفقات."}, status=404)
        media_path = BACKUP_DIR / manifest["media_file"]
        response = FileResponse(media_path.open("rb"), as_attachment=True,
                                filename=f"AHT-RMS-{backup_id}-media.tar.gz")
        response["X-Content-Type-Options"] = "nosniff"
        return response
    except CommandError as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    except OSError:
        logger.exception("Failed to download backup attachments %s", backup_id)
        return JsonResponse({"error": "تعذر قراءة أرشيف المرفقات."}, status=500)


@login_required
@csrf_protect
@require_POST
def maintenance_delete(request, backup_id):
    if not _admin(request):
        return JsonResponse({"error": "هذه الوظيفة متاحة لمدير النظام فقط."}, status=403)
    if not re.fullmatch(r"[0-9]{8}-[0-9]{6}-[a-f0-9]{8}", backup_id):
        return JsonResponse({"error": "معرف النسخة غير صالح."}, status=400)
    try:
        payload = json.loads(request.body or "{}")
    except (ValueError, UnicodeDecodeError):
        return JsonResponse({"error": "الطلب غير صالح."}, status=400)
    if not isinstance(payload, dict) or payload.get("confirmation") != backup_id:
        return JsonResponse({"error": "تأكيد حذف النسخة غير صحيح."}, status=400)
    lock_path = BACKUP_DIR / ".maintenance.lock"
    try:
        fd = acquire_maintenance_lock()
    except BlockingIOError:
        return JsonResponse({"error": "هناك عملية صيانة أخرى قيد التنفيذ."}, status=409)
    except OSError:
        logger.exception("Failed to acquire maintenance lock")
        return JsonResponse({"error": "تعذر حجز عملية الحذف."}, status=500)
    try:
        if (BACKUP_DIR / ".restore-pending").is_file():
            return JsonResponse(
                {"error": "لا يمكن حذف النسخ الاحتياطية أثناء وجود استعادة معلقة؛ احتفظ بنسخة الأمان حتى اكتمال المعالجة."},
                status=409,
            )
        manifest_path = BACKUP_DIR / f"{backup_id}.json"
        dump_path = BACKUP_DIR / f"{backup_id}.dump"
        if not manifest_path.is_file() or not dump_path.is_file():
            return JsonResponse({"error": "النسخة غير موجودة."}, status=404)
        # Remove the dump first; an interrupted deletion must never leave a listed
        # backup that points to a missing or incomplete dump.
        dump_path.unlink()
        media_path = BACKUP_DIR / (backup_id + '.media.tar.gz')
        if media_path.exists():
            media_path.unlink()
        manifest_path.unlink()
    except OSError:
        logger.exception("Failed to delete backup %s", backup_id)
        return JsonResponse({"error": "تعذر حذف النسخة بالكامل. حدّث القائمة."}, status=500)
    finally:
        try:
            os.close(fd)
        except OSError:
            logger.exception("Failed to release maintenance lock")
    return JsonResponse({"deleted": backup_id})
