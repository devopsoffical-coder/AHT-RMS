import { useCallback, useEffect, useState } from "react";

type Backup = { id: string; created_at: string; label: string; size_bytes: number; sha256: string; verified: boolean; media_file?: string; media_size_bytes?: number };
const ACTIVE_JOB_KEY = "aht-rms-maintenance-job";

type Job = { job_id?: string; status: "queued" | "running" | "success" | "failed"; action?: string; message?: string; backup?: Backup; restored_backup?: Backup; safety_backup?: Backup };

function csrfToken() {
  return document.cookie.split("; ").find(part => part.startsWith("csrftoken="))?.split("=")[1] || "";
}

async function request<T>(url: string, options: RequestInit = {}): Promise<T> {
  const headers = new Headers(options.headers || {});
  if (options.body) headers.set("Content-Type", "application/json");
  if (options.method && options.method !== "GET") headers.set("X-CSRFToken", csrfToken());
  const response = await fetch(url, { ...options, headers, credentials: "same-origin" });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || data.detail || "تعذر تنفيذ العملية.");
  return data as T;
}

function formatSize(bytes: number) {
  if (!bytes) return "—";
  const mb = bytes / 1024 / 1024;
  return mb >= 1024 ? `${(mb / 1024).toFixed(2)} GB` : `${mb.toFixed(1)} MB`;
}

export default function Maintenance() {
  const [recoveryRequired, setRecoveryRequired] = useState(false);
  const [backups, setBackups] = useState<Backup[]>([]);
  const [selected, setSelected] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const [jobId, setJobId] = useState(() => {
    const saved = window.sessionStorage.getItem(ACTIVE_JOB_KEY) || "";
    return /^[a-f0-9]{32}$/.test(saved) ? saved : "";
  });
  const [job, setJob] = useState<Job | null>(null);
  const [busy, setBusy] = useState(() => Boolean(window.sessionStorage.getItem(ACTIVE_JOB_KEY)));
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    const data = await request<{ backups: Backup[]; recovery_required: boolean }>("/api/maintenance/backups/");
    setBackups(data.backups);
    setRecoveryRequired(data.recovery_required);
    setSelected(current => data.backups.some(item => item.id === current) ? current : data.backups[0]?.id || "");
  }, []);

  useEffect(() => { void load().catch(e => setError(e instanceof Error ? e.message : "تعذر تحميل النسخ.")); }, [load]);

  useEffect(() => {
    if (!jobId) return;
    let cancelled = false;
    let failures = 0;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const poll = async () => {
      try {
        const data = await request<Job>(`/api/maintenance/jobs/${jobId}/`);
        if (cancelled) return;
        failures = 0;
        setError("");
        setJob(data);
        if (data.status === "success" || data.status === "failed") {
          window.sessionStorage.removeItem(ACTIVE_JOB_KEY);
          setBusy(false);
          await load();
          if (data.status === "success") {
            setConfirmation("");
            if (data.action === "reset" || data.action === "restore") {
              window.setTimeout(() => window.location.reload(), 500);
            }
          }
          return;
        }
      } catch (e) {
        if (!cancelled) {
          failures += 1;
          if (failures >= 3) {
            setError("تعذر متابعة حالة المهمة. قد تظل العملية قيد التنفيذ؛ أعد محاولة المتابعة قبل بدء عملية أخرى.");
            return;
          }
        }
      }
      if (!cancelled) timer = setTimeout(poll, failures ? 3000 : 1500);
    };
    void poll();
    return () => { cancelled = true; if (timer) clearTimeout(timer); };
  }, [jobId, load]);

  const start = async (action: "backup" | "reset" | "restore" | "recover") => {
    setBusy(true); setError(""); setJob(null);
    try {
      const data = await request<{ job_id: string }>("/api/maintenance/start/", {
        method: "POST",
        body: JSON.stringify({
          action,
          confirmation,
          backup_id: selected,
        }),
      });
      window.sessionStorage.setItem(ACTIVE_JOB_KEY, data.job_id);
      setJobId(data.job_id);
      setJob({ status: "queued", action, message: "تم إرسال العملية إلى الخادم." });
    } catch (e) {
      setBusy(false);
      setError(e instanceof Error ? e.message : "تعذر بدء العملية.");
    }
  };

  const retryPolling = () => {
    const active = jobId;
    if (!active) return;
    setError("");
    setJobId("");
    window.setTimeout(() => setJobId(active), 0);
  };

  const deleteBackup = async (id: string) => {
    if (busy || !window.confirm("سيتم حذف نسخة قاعدة البيانات نهائيًا. هل تريد المتابعة؟")) return;
    setBusy(true); setError("");
    try {
      await request<{ deleted: string }>(`/api/maintenance/backups/${id}/delete/`, {
        method: "POST", body: JSON.stringify({ confirmation: id }),
      });
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "تعذر حذف النسخة.");
    } finally {
      setBusy(false);
    }
  };

  const startReset = () => {
    if (confirmation !== "إعادة ضبط البرنامج") {
      setError("اكتب عبارة «إعادة ضبط البرنامج» كما هي لتأكيد المسح الكامل.");
      return;
    }
    if (!window.confirm("سيتم حفظ نسخة احتياطية والتحقق منها أولًا، ثم مسح جميع البيانات بما فيها الشركة والمستخدمون. هل تريد المتابعة؟")) return;
    void start("reset");
  };

  const startRestore = () => {
    if (!selected) { setError("اختر نسخة احتياطية أولًا."); return; }
    if (!window.confirm("سيتم حفظ نسخة أمان من قاعدة البيانات والمرفقات الحالية ثم استعادة النسخة المختارة. النسخ القديمة قد لا تحتوي على المرفقات. هل تريد المتابعة؟")) return;
    void start("restore");
  };

  const startRecovery = () => {
    if (confirmation !== "استعادة نسخة الأمان") return;
    if (window.confirm("سيتم استبدال قاعدة البيانات والمرفقات الحالية بنسخة الأمان السابقة للاستعادة المنقطعة. هل تريد المتابعة؟")) void start("recover");
  };

  return (
    <section className="panel">
      <div className="panel-head">
        <div><span className="eyebrow">BACKUP & RECOVERY</span><h2>النسخ الاحتياطي والاستعادة</h2>
          <p>العمليات متاحة لمدير النظام فقط. كل نسخة قاعدة بيانات تُفحص باستخدام SHA-256 ويفحص PostgreSQL إمكانية قراءتها قبل اعتمادها. النسخ الجديدة تشمل المرفقات والصور.</p>
        </div>
        <button className="secondary" disabled={busy} onClick={() => void load().catch(e => setError(e instanceof Error ? e.message : "تعذر تحديث النسخ."))}>تحديث القائمة ↻</button>
      </div>

      {error && <div className="alert" role="alert"><span>{error}</span>{jobId && busy && <button onClick={retryPolling}>إعادة متابعة المهمة</button>}<button onClick={() => setError("")}>إغلاق</button></div>}

      {recoveryRequired && <div className="alert" role="alert"><strong>استعادة سابقة غير مكتملة — البرنامج متوقف لحماية البيانات.</strong><p>يمكن الرجوع إلى نسخة الأمان السابقة بعد تأكيد مدير النظام.</p><input value={confirmation} onChange={e => setConfirmation(e.target.value)} placeholder="استعادة نسخة الأمان" disabled={busy}/><button className="danger" disabled={busy || confirmation !== "استعادة نسخة الأمان"} onClick={startRecovery}>معالجة الاستعادة المنقطعة</button></div>}

      <div className="settings-grid">
        <div className="settings-card">
          <strong>إنشاء نسخة احتياطية</strong>
          <span>نسخة من قاعدة البيانات والمرفقات والصور مع التحقق من سلامة الملفات.</span>
          <button className="primary" disabled={busy || recoveryRequired} onClick={() => void start("backup")}>إنشاء نسخة الآن</button>
        </div>
        <div className="settings-card">
          <strong>استعادة نسخة محفوظة</strong>
          <span>تستعيد قاعدة البيانات والمرفقات إن كانت متوفرة في النسخة. يتم حفظ نسخة أمان كاملة قبل الاستعادة.</span>
          <select value={selected} onChange={e => setSelected(e.target.value)} disabled={busy}>
            <option value="">اختر نسخة احتياطية</option>
            {backups.map(item => <option key={item.id} value={item.id}>{new Date(item.created_at).toLocaleString("ar-EG")} · {item.label} · {formatSize(item.size_bytes)}</option>)}
          </select>
          <button className="secondary" disabled={busy || recoveryRequired || !selected} onClick={startRestore}>استعادة النسخة المختارة</button>
        </div>
        <div className="settings-card">
          <strong>إعادة ضبط البرنامج بالكامل</strong>
          <span>ينشئ النظام نسخة احتياطية كاملة ثم يمسح بيانات الشركة والمستخدمين والعمليات. لا تحذف العملية ملفات المرفقات من القرص. بعد ذلك تظهر صفحة إنشاء أول مستخدم وشركة.</span>
          <label>اكتب عبارة التأكيد: إعادة ضبط البرنامج
            <input value={confirmation} onChange={e => setConfirmation(e.target.value)} disabled={busy} placeholder="إعادة ضبط البرنامج" />
          </label>
          <button className="danger" disabled={busy || recoveryRequired || confirmation !== "إعادة ضبط البرنامج"} onClick={startReset}>حفظ نسخة ثم إعادة الضبط</button>
        </div>
      </div>

      <h3>النسخ الاحتياطية المتاحة ({backups.length})</h3>
      <div className="table-wrap"><table><thead><tr><th>تاريخ النسخة</th><th>الوصف</th><th>الحجم</th><th>التحقق</th><th>معرف النسخة</th><th>تنزيل</th><th>حذف</th></tr></thead><tbody>
        {backups.map(item => <tr key={item.id}><td>{new Date(item.created_at).toLocaleString("ar-EG")}</td><td>{item.label}</td><td>{formatSize(item.size_bytes)}</td><td>{item.verified ? (item.media_file ? "سليمة (قاعدة البيانات والمرفقات)" : "سليمة (قاعدة البيانات فقط)") : "غير معتمدة"}</td><td><code>{item.id}</code></td><td><a className="backup-download" href={`/api/maintenance/backups/${item.id}/download/`}>تنزيل قاعدة البيانات</a>{item.media_file && <> · <a className="backup-download" href={`/api/maintenance/backups/${item.id}/media/`}>تنزيل المرفقات</a></>}</td><td><button className="danger" disabled={busy} onClick={() => void deleteBackup(item.id)} aria-label={`حذف النسخة ${item.id}`}>حذف</button></td></tr>)}
        {!backups.length && <tr><td colSpan={7} className="empty">لا توجد نسخ احتياطية حتى الآن.</td></tr>}
      </tbody></table></div>

      {job && <div className="notice" aria-live="polite">
        <strong>{job.status === "success" ? "اكتملت العملية" : job.status === "failed" ? "فشلت العملية" : "العملية قيد التنفيذ"}</strong>
        <p>{job.message || "جارٍ تنفيذ العملية..."}</p>
        {job.backup && <small>النسخة الناتجة: {job.backup.id} · {formatSize(job.backup.size_bytes)}</small>}
        {job.safety_backup && <small>نسخة الأمان قبل الاستعادة: {job.safety_backup.id}</small>}
      </div>}
    </section>
  );
}
