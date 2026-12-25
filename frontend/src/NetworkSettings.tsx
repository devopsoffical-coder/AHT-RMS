import { useEffect, useState } from "react";

type NetworkConfiguration = {
  lan_address: string;
  lan_adapter_id: string;
  lan_adapters: { id: string; name: string; address: string }[];
  lan_url: string;
  allowed_hosts: string[];
  trusted_origins: string[];
  public_base_url: string;
  effective_allowed_hosts: string[];
  effective_trusted_origins: string[];
  app_port: string;
  app_port_editable: boolean;
  port_note: string;
  updated_at: string | null;
};

function csrfToken() {
  return document.cookie.split("; ").find(part => part.startsWith("csrftoken="))?.split("=")[1] || "";
}

async function request<T>(method: "GET" | "PUT", payload?: unknown): Promise<T> {
  const headers = new Headers();
  if (method === "PUT") {
    headers.set("Content-Type", "application/json");
    headers.set("X-CSRFToken", csrfToken());
  }
  const response = await fetch("/api/system/network-settings/", {
    method, headers, credentials: "same-origin",
    body: payload === undefined ? undefined : JSON.stringify(payload),
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || "تعذر تحميل أو حفظ إعدادات الشبكة.");
  return data as T;
}

export default function NetworkSettings() {
  const [config, setConfig] = useState<NetworkConfiguration | null>(null);
  const [adapterId, setAdapterId] = useState("");
  const [allowedHosts, setAllowedHosts] = useState("");
  const [trustedOrigins, setTrustedOrigins] = useState("");
  const [publicBaseUrl, setPublicBaseUrl] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);

  const load = async () => {
    setError("");
    const data = await request<NetworkConfiguration>("GET");
    setConfig(data);
    setAdapterId(data.lan_adapter_id || "");
    setAllowedHosts(data.allowed_hosts.join("\n"));
    setTrustedOrigins(data.trusted_origins.join("\n"));
    setPublicBaseUrl(data.public_base_url || "");
  };

  useEffect(() => {
    void load().catch(err => setError(err instanceof Error ? err.message : "تعذر تحميل إعدادات الشبكة."));
  }, []);

  const save = async () => {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const data = await request<NetworkConfiguration>("PUT", {
        allowed_hosts: allowedHosts.split(/\r?\n|,/).map(value => value.trim()).filter(Boolean),
        trusted_origins: trustedOrigins.split(/\r?\n|,/).map(value => value.trim()).filter(Boolean),
        public_base_url: publicBaseUrl.trim(),
        lan_adapter_id: adapterId,
      });
      setConfig(data);
      setAllowedHosts(data.allowed_hosts.join("\n"));
      setTrustedOrigins(data.trusted_origins.join("\n"));
      setPublicBaseUrl(data.public_base_url || "");
      setNotice("تم حفظ إعدادات الشبكة وتطبيقها على الخادم.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "تعذر حفظ إعدادات الشبكة.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="panel">
      <div className="panel-head">
        <div><span className="eyebrow">LAN & NETWORK</span><h2>إعدادات الشبكة والاتصال المحلي</h2>
          <p>يعرض عنوان كارت الشبكة المكتشف من Windows تلقائيًا بعد تشغيل خدمة المزامنة المحلية.</p></div>
      </div>
      {error && <div className="alert" role="alert">{error}</div>}
      {notice && <div className="notice" role="status">{notice}</div>}
      {config && <>
        <label>كارت الشبكة المفضل
          <select value={adapterId} onChange={e => setAdapterId(e.target.value)}>
            <option value="">اختيار تلقائي</option>
            {config.lan_adapter_id && !config.lan_adapters.some(a => a.id === config.lan_adapter_id) && <option value={config.lan_adapter_id}>الكارت المختار غير متصل</option>}
            {config.lan_adapters.map(a => <option key={a.id} value={a.id}>{a.name} — {a.address}</option>)}
          </select>
          <small>يتم اكتشاف الكروت بواسطة خدمة Windows؛ لا يتحول الكارت المختار تلقائيًا عند فصله.</small>
        </label>
        <div className="detail-grid">
          <div><small>عنوان كارت الشبكة المكتشف تلقائيًا</small><b>{config.lan_address || "لم تتم مزامنة كارت الشبكة"}</b></div>
          <div><small>رابط الدخول من الأجهزة الأخرى</small><b>{config.lan_url ? <a href={config.lan_url}>{config.lan_url}</a> : "غير متاح"}</b></div>
          <div><small>منفذ الدخول المنشور حاليًا</small><b>{config.app_port}</b></div>
          <div><small>حالة إدارة المنفذ</small><b>{config.app_port_editable ? "قابل للتعديل" : "يديره Docker على الخادم"}</b></div>
          <div><small>آخر تحديث</small><b>{config.updated_at ? new Date(config.updated_at).toLocaleString("ar-EG") : "لم يتم التحديث بعد"}</b></div>
        </div>
        <div className="field-hint">{config.port_note}</div>
        <div className="form-grid">
          <label>عناوين IP وأسماء الأجهزة المسموح بها
            <textarea rows={5} value={allowedHosts} onChange={e => setAllowedHosts(e.target.value)} placeholder={"localhost\n127.0.0.1\n192.168.1.100\naht-server"} />
            <small>اكتب عنوانًا واحدًا في كل سطر. لا تكتب http أو رقم المنفذ.</small>
          </label>
          <label>المصادر الموثوقة لاتصال المتصفح
            <textarea rows={5} value={trustedOrigins} onChange={e => setTrustedOrigins(e.target.value)} placeholder={"http://192.168.1.100:8081\nhttp://aht-server:8081"} />
            <small>اكتب الرابط كاملًا مع http أو https ورقم المنفذ، ويجب أن يكون اسم الجهاز موجودًا في القائمة الأولى.</small>
          </label>
          <label>عنوان النظام الرئيسي (اختياري)
            <input value={publicBaseUrl} onChange={e => setPublicBaseUrl(e.target.value)} placeholder="http://192.168.1.100:8081" />
            <small>يُحفظ لاستخدامه في الروابط والإشعارات المستقبلية.</small>
          </label>
        </div>
        <div className="quick-actions">
          <button className="primary" disabled={busy} onClick={() => void save()}>{busy ? "جارٍ الحفظ..." : "حفظ وتطبيق إعدادات الشبكة"}</button>
          <button className="secondary" disabled={busy} onClick={() => void load().catch(err => setError(err instanceof Error ? err.message : "تعذر تحميل الإعدادات."))}>إعادة تحميل</button>
        </div>
        <h3>العناوين الفعالة حاليًا</h3>
        <div className="detail-grid">
          <div><small>الأجهزة المسموح بها</small><b>{config.effective_allowed_hosts.join(" · ") || "لا توجد عناوين"}</b></div>
          <div><small>المصادر الموثوقة</small><b>{config.effective_trusted_origins.join(" · ") || "لا توجد مصادر"}</b></div>
        </div>
      </>}
    </section>
  );
}
