import hashlib
import json
import os
import re
import shutil
import tempfile
import subprocess
import tarfile
import uuid
from datetime import datetime, timezone
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction


BACKUP_DIR = Path(os.getenv("RMS_BACKUP_DIR", "/backups")).resolve()
JOB_DIR = BACKUP_DIR / "jobs"
RESTORE_PENDING = BACKUP_DIR / ".restore-pending"
MEDIA_INTERNAL_PREFIX = ".rms-media-"


def db_env():
    return {
        **os.environ,
        "PGHOST": os.getenv("POSTGRES_HOST", "db"),
        "PGPORT": os.getenv("POSTGRES_PORT", "5432"),
        "PGDATABASE": os.getenv("POSTGRES_DB", "aht_rms"),
        "PGUSER": os.getenv("POSTGRES_USER", "aht_rms"),
        "PGPASSWORD": os.getenv("POSTGRES_PASSWORD", ""),
    }


def write_job(job_id, **values):
    JOB_DIR.mkdir(parents=True, exist_ok=True)
    path = JOB_DIR / f"{job_id}.json"
    current = {}
    if path.exists():
        current = json.loads(path.read_text(encoding="utf-8"))
    current.update(values, updated_at=datetime.now(timezone.utc).isoformat())
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(current, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(path)


def sha256_file(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def run_checked(args, *, env=None):
    result = subprocess.run(args, env=env or db_env(), capture_output=True, text=True)
    if result.returncode:
        raise CommandError((result.stderr or result.stdout or "فشل أمر قاعدة البيانات")[-5000:])
    return result.stdout


def make_backup(label):
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup_id = f"{stamp}-{uuid.uuid4().hex[:8]}"
    dump_path = BACKUP_DIR / f"{backup_id}.dump"
    media_path = BACKUP_DIR / f"{backup_id}.media.tar.gz"
    try:
        return _write_backup(backup_id, dump_path, media_path, label)
    except Exception:
        dump_path.unlink(missing_ok=True)
        media_path.unlink(missing_ok=True)
        (BACKUP_DIR / f"{backup_id}.json").unlink(missing_ok=True)
        raise


def _write_backup(backup_id, dump_path, media_path, label):
    run_checked(["pg_dump", "--format=custom", "--no-owner", "--no-privileges", "--file", str(dump_path)])
    run_checked(["pg_restore", "--list", str(dump_path)])
    media_root = Path(settings.MEDIA_ROOT).resolve()
    media_root.mkdir(parents=True, exist_ok=True)
    with tarfile.open(media_path, "w:gz") as archive:
        for item in sorted(media_root.rglob("*")):
            if item.relative_to(media_root).parts[0].startswith(MEDIA_INTERNAL_PREFIX):
                raise CommandError("توجد ملفات استعادة معلقة؛ راجع المدير قبل إنشاء نسخة.")
            if item.is_symlink():
                raise CommandError("لا يمكن نسخ المرفقات التي تحتوي على روابط رمزية.")
            if item.is_file():
                archive.add(item, arcname=item.relative_to(media_root).as_posix(), recursive=False)
    with tarfile.open(media_path, "r:gz") as archive:
        for member in archive:
            if not member.isfile() or member.name.startswith("/") or ".." in Path(member.name).parts:
                raise CommandError("محتويات أرشيف المرفقات غير آمنة.")
    checksum = sha256_file(dump_path)
    manifest = {
        "id": backup_id, "created_at": datetime.now(timezone.utc).isoformat(),
        "label": label, "file": dump_path.name, "size_bytes": dump_path.stat().st_size,
        "sha256": checksum, "format": "postgres-custom", "verified": True,
        "media_file": media_path.name, "media_size_bytes": media_path.stat().st_size,
        "media_sha256": sha256_file(media_path),
    }
    manifest_path = BACKUP_DIR / f"{backup_id}.json"
    temp_path = manifest_path.with_suffix(".tmp")
    try:
        temp_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        temp_path.replace(manifest_path)
    finally:
        temp_path.unlink(missing_ok=True)
    return manifest


def verified_backup(backup_id):
    if not re.fullmatch(r"[0-9]{8}-[0-9]{6}-[a-f0-9]{8}", backup_id):
        raise CommandError("معرف النسخة الاحتياطية غير صالح.")
    manifest_path = BACKUP_DIR / f"{backup_id}.json"
    if not manifest_path.is_file():
        raise CommandError("ملف بيانات النسخة الاحتياطية غير موجود.")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise CommandError("تعذر قراءة بيانات النسخة الاحتياطية.") from exc
    if (
        not isinstance(manifest, dict)
        or manifest.get("id") != backup_id
        or manifest.get("format") != "postgres-custom"
        or manifest.get("verified") is not True
        or not re.fullmatch(r"[a-f0-9]{64}", str(manifest.get("sha256", "")))
        or not isinstance(manifest.get("size_bytes"), int)
        or manifest.get("size_bytes", 0) <= 0
    ):
        raise CommandError("بيانات النسخة الاحتياطية غير مكتملة أو غير معتمدة.")
    filename = manifest.get("file")
    if not isinstance(filename, str) or filename != f"{backup_id}.dump":
        raise CommandError("اسم ملف النسخة الاحتياطية غير صالح.")
    dump_path = (BACKUP_DIR / filename).resolve()
    if dump_path.parent != BACKUP_DIR or not dump_path.is_file():
        raise CommandError("ملف النسخة الاحتياطية غير موجود أو مساره غير آمن.")
    if dump_path.stat().st_size != manifest["size_bytes"]:
        raise CommandError("حجم ملف النسخة لا يطابق بياناته المسجلة.")
    if sha256_file(dump_path) != manifest["sha256"]:
        raise CommandError("فشل التحقق من سلامة النسخة الاحتياطية (SHA-256).")
    run_checked(["pg_restore", "--list", str(dump_path)])
    media_name = manifest.get("media_file")
    if media_name is not None:
        media_path = BACKUP_DIR / f"{backup_id}.media.tar.gz"
        if (media_name != media_path.name or not media_path.is_file()
                or media_path.stat().st_size != manifest.get("media_size_bytes")
                or sha256_file(media_path) != manifest.get("media_sha256")):
            raise CommandError("فشل التحقق من سلامة نسخة المرفقات.")
        try:
            with tarfile.open(media_path, "r:gz") as archive:
                for member in archive:
                    if not member.isfile() or member.name.startswith("/") or ".." in Path(member.name).parts:
                        raise CommandError("محتويات أرشيف المرفقات غير آمنة.")
        except (tarfile.TarError, OSError) as exc:
            raise CommandError("تعذر قراءة أرشيف المرفقات.") from exc
    return manifest, dump_path


def restore_database(dump_path):
    connection.ensure_connection()
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            "WHERE datname = current_database() AND pid <> pg_backend_pid()"
        )
    connection.close()
    run_checked([
        "pg_restore", "--clean", "--if-exists", "--no-owner", "--no-privileges",
        "--single-transaction", "--exit-on-error", "--dbname", db_env()["PGDATABASE"],
        str(dump_path),
    ])


def restore_media(backup_id, manifest, *, recovery=False):
    if not manifest.get("media_file"):
        return False
    root = Path(settings.MEDIA_ROOT).resolve()
    root.mkdir(parents=True, exist_ok=True)
    previous = root / f"{MEDIA_INTERNAL_PREFIX}previous-{backup_id}"
    stale = [item for item in root.iterdir() if item.name.startswith(MEDIA_INTERNAL_PREFIX)]
    if stale and not recovery:
        raise CommandError("توجد ملفات استعادة معلقة؛ راجع المدير قبل المتابعة.")
    if any(item.is_symlink() or not item.is_dir() for item in stale):
        raise CommandError("ملفات الاستعادة المعلقة غير آمنة.")
    stage = Path(tempfile.mkdtemp(prefix=f"{MEDIA_INTERNAL_PREFIX}stage-", dir=root))
    try:
        with tarfile.open(BACKUP_DIR / manifest["media_file"], "r:gz") as archive:
            for member in archive:
                if (not member.isfile() or member.name.startswith("/") or ".." in Path(member.name).parts
                        or Path(member.name).parts[0].startswith(MEDIA_INTERNAL_PREFIX)):
                    raise CommandError("مسار مرفق غير آمن.")
                target = stage / member.name
                target.parent.mkdir(parents=True, exist_ok=True)
                source = archive.extractfile(member)
                if source is None:
                    raise CommandError("تعذر قراءة المرفق.")
                with source, target.open("wb") as output:
                    shutil.copyfileobj(source, output)
        if previous.exists():
            raise CommandError("مجلد استعادة سابق يحتاج مراجعة المدير.")
        previous.mkdir()
        moved_old, moved_new = [], []
        try:
            # MEDIA_ROOT may itself be a Docker volume mount; only rename
            # its children, never the mounted root.
            for item in list(root.iterdir()):
                if item.name.startswith(MEDIA_INTERNAL_PREFIX):
                    continue
                item.rename(previous / item.name)
                moved_old.append(item.name)
            for item in list(stage.iterdir()):
                item.rename(root / item.name)
                moved_new.append(item.name)
        except Exception:
            for name in reversed(moved_new):
                (root / name).rename(stage / name)
            for name in reversed(moved_old):
                (previous / name).rename(root / name)
            raise
        shutil.rmtree(previous)
        for item in stale:
            shutil.rmtree(item)
        return True
    finally:
        if stage.exists():
            shutil.rmtree(stage)


class Command(BaseCommand):
    help = "Run verified AHT RMS database backup, reset, or restore jobs."

    def add_arguments(self, parser):
        parser.add_argument("action", choices=["backup", "reset", "restore", "recover"])
        parser.add_argument("--job-id", required=True)
        parser.add_argument("--backup-id")

    def handle(self, *args, **options):
        action, job_id = options["action"], options["job_id"]
        if not re.fullmatch(r"[a-f0-9]{32}", job_id):
            raise CommandError("معرف المهمة غير صالح.")
        JOB_DIR.mkdir(parents=True, exist_ok=True)
        try:
            write_job(job_id, status="running", action=action, message="بدأ تنفيذ العملية.")
            if action == "backup":
                manifest = make_backup("نسخة احتياطية يدوية")
                write_job(job_id, status="success", message="تم إنشاء نسخة احتياطية والتحقق منها.", backup=manifest)
                return

            # Enforce recovery mode here as well as in the HTTP endpoint.
            # A direct management-command invocation must not overwrite the
            # rollback marker or create a new backup from partially restored data.
            if RESTORE_PENDING.exists() and action != "recover":
                raise CommandError("توجد استعادة معلقة. نفّذ استعادة نسخة الأمان أولاً.")

            if action == "recover":
                if not RESTORE_PENDING.is_file():
                    raise CommandError("لا توجد استعادة معلقة تحتاج معالجة.")
                try:
                    pending = json.loads(RESTORE_PENDING.read_text(encoding="utf-8"))
                    safety, safety_dump = verified_backup(pending["safety_backup_id"])
                except (OSError, ValueError, KeyError, TypeError) as exc:
                    raise CommandError("تعذر قراءة بيانات الاستعادة المعلقة.") from exc
                if not safety.get("media_file"):
                    raise CommandError("نسخة الأمان لا تحتوي على المرفقات؛ يلزم تدخل المدير.")
                restore_database(safety_dump)
                media_restored = restore_media(safety["id"], safety, recovery=True)
                RESTORE_PENDING.unlink()
                write_job(job_id, status="success", message="تم الرجوع إلى نسخة الأمان السابقة للاستعادة.", safety_backup=safety, media_restored=media_restored)
                return

            if action == "reset":
                manifest = make_backup("نسخة تلقائية قبل إعادة الضبط")
                # Keep the migration ledger so the installed schema remains intact.
                with transaction.atomic():
                    with connection.cursor() as cursor:
                        cursor.execute("""
                            SELECT tablename FROM pg_tables
                            WHERE schemaname = 'public'
                              AND tablename NOT IN (
                                'django_migrations',
                                'django_content_type',
                                'auth_permission',
                                'network_configurations'
                              )
                            ORDER BY tablename
                        """)
                        tables = [row[0] for row in cursor.fetchall()]
                        if tables:
                            names = ", ".join(connection.ops.quote_name(name) for name in tables)
                            cursor.execute(f"TRUNCATE TABLE {names} RESTART IDENTITY CASCADE")
                        # Keep the network configuration itself, but clear the updater
                        # reference because all user accounts are removed by reset.
                        cursor.execute(
                            "UPDATE network_configurations SET updated_by_id = NULL, updated_at = NOW() WHERE id = 1"
                        )
                write_job(job_id, status="success", message="تمت إعادة ضبط البيانات بعد حفظ نسخة احتياطية والتحقق منها.", backup=manifest)
                return

            backup_id = options.get("backup_id") or ""
            manifest, dump_path = verified_backup(backup_id)
            safety = make_backup("نسخة أمان تلقائية قبل الاستعادة")
            safety_dump = BACKUP_DIR / safety["file"]
            marker_temp = BACKUP_DIR / f".restore-pending-{job_id}.tmp"
            marker_temp.write_text(json.dumps({"job_id": job_id, "backup_id": backup_id, "safety_backup_id": safety["id"]}), encoding="utf-8")
            marker_temp.replace(RESTORE_PENDING)
            try:
                restore_database(dump_path)
                media_restored = restore_media(backup_id, manifest)
            except Exception as restore_error:
                # A failed pg_restore is transactional. If media replacement fails
                # after DB commit, put the verified pre-restore database back.
                try:
                    restore_database(safety_dump)
                except Exception as rollback_error:
                    raise CommandError(
                        "فشلت الاستعادة وفشل الرجوع لنسخة الأمان. "
                        f"نسخة الأمان: {safety['id']}. راجع المدير فورًا. "
                        f"خطأ الاستعادة: {restore_error}; خطأ الرجوع: {rollback_error}"
                    ) from rollback_error
                raise CommandError(
                    f"فشلت الاستعادة وتم الرجوع لقاعدة البيانات السابقة. "
                    f"نسخة الأمان: {safety['id']}. السبب: {restore_error}"
                ) from restore_error
            RESTORE_PENDING.unlink()
            write_job(job_id, status="success", message="تمت استعادة النسخة والتحقق منها." if media_restored else "تمت استعادة قاعدة البيانات فقط؛ النسخة القديمة لا تحتوي على المرفقات.", restored_backup=manifest, safety_backup=safety, media_restored=media_restored)
        except Exception as exc:
            write_job(job_id, status="failed", message=str(exc)[:5000])
            raise
