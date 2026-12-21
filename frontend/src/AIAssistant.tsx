import "./ai-assistant.css";
import { useEffect, useState, type FormEvent } from "react";

type Message = { role: "user" | "assistant"; content: string };
type Provider = "cloud" | "local";

function csrfToken() {
  return document.cookie.split("; ").find((part) => part.startsWith("csrftoken="))?.split("=")[1] || "";
}

export default function AIAssistant() {
  const [open, setOpen] = useState(false);
  const [messages, setMessages] = useState<Message[]>([]);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [provider, setProvider] = useState<Provider | null>(null);
  const [userName, setUserName] = useState("بك");

  useEffect(() => {
    let active = true;
    fetch("/api/auth/me/", { credentials: "same-origin" })
      .then(async response => {
        if (!response.ok) throw new Error("تعذر تحميل بيانات المستخدم.");
        return response.json();
      })
      .then(data => {
        const user = data.user || {};
        const fullName = [user.first_name, user.last_name].filter(Boolean).join(" ").trim();
        if (active && (fullName || user.username)) setUserName(fullName || user.username);
      })
      .catch(() => {
        if (active) setUserName("بك");
      });
    return () => { active = false; };
  }, []);

  const send = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const question = draft.trim();
    if (!question || busy) return;
    const next: Message[] = [...messages, { role: "user", content: question }];
    setMessages(next);
    setDraft("");
    setBusy(true);
    setError("");
    try {
      const response = await fetch("/api/ai/chat/", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json", "X-CSRFToken": csrfToken() },
        body: JSON.stringify({ messages: next.slice(-12) }),
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(data.error || "تعذر الاتصال بالمساعد.");
      setMessages([...next, { role: "assistant", content: data.answer }]);
      setProvider(data.provider === "local" ? "local" : "cloud");
      if (data.user_name) setUserName(data.user_name);
    } catch (err) {
      setError(err instanceof Error ? err.message : "حدث خطأ غير متوقع.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="ai-assistant-root" dir="rtl">
      {open && (
        <section className="ai-assistant-panel" aria-label="مساعد AHT الذكي">
          <header className="ai-assistant-header">
            <div><strong>مساعد AHT الذكي</strong><small>مساعد شخصي · قراءة آمنة للبيانات</small></div>
            <button type="button" onClick={() => setOpen(false)} aria-label="إغلاق المساعد">×</button>
          </header>
          <div className="ai-assistant-status">
            <span className="ai-assistant-dot" />
            {provider === "local" ? "يعمل عبر النموذج المحلي" : provider === "cloud" ? "يعمل عبر النموذج السحابي" : "سيختار المزود المتاح تلقائيًا"}
          </div>
          <div className="ai-assistant-messages" aria-live="polite">
            {messages.length === 0 && (
              <div className="ai-assistant-welcome">
                <strong>أهلاً يا {userName} 👋</strong>
                <p>أنا مساعدك في AHT RMS. أقدر أشرح لك النظام وأساعدك في متابعة المرتجعات والفواتير والمخزون حسب صلاحيات حسابك.</p>
                <small>القراءة فقط مفعّلة للأدوات المصرح بها. لا أنفذ أي تعديل أو ترحيل.</small>
              </div>
            )}
            {messages.map((message, index) => (
              <div className={message.role === "user" ? "ai-message ai-message-user" : "ai-message ai-message-assistant"} key={index}>
                {message.content}
              </div>
            ))}
            {busy && <div className="ai-message ai-message-assistant">جارٍ التفكير والرد...</div>}
          </div>
          {error && <div className="ai-assistant-error" role="alert">{error}</div>}
          <form className="ai-assistant-form" onSubmit={send}>
            <textarea value={draft} onChange={(event) => setDraft(event.target.value)} rows={2} maxLength={4000} placeholder="اكتب سؤالك هنا..." disabled={busy} />
            <button type="submit" disabled={busy || !draft.trim()}>{busy ? "..." : "إرسال"}</button>
          </form>
          <footer className="ai-assistant-footer">البيانات التجارية لا تُرسل للسحابة افتراضيًا. لا ترسل كلمات مرور أو بيانات سرية.</footer>
        </section>
      )}
      <button className="ai-assistant-launcher" type="button" onClick={() => setOpen((value) => !value)} aria-expanded={open}>
        <span>✦</span> مساعد AI
      </button>
    </div>
  );
}
