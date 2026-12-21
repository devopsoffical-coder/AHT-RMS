import { useCallback, useEffect, useState } from "react";

type BalanceRow = {
  customer_id?: number; supplier_id?: number;
  customer_code?: string; supplier_code?: string;
  customer_name?: string; supplier_name?: string;
  balance_due: string;
};
function csrf() { return document.cookie.split("; ").find(x => x.startsWith("csrftoken="))?.split("=")[1] || ""; }
async function api<T>(url: string): Promise<T> {
  const response = await fetch(url, { credentials: "same-origin", headers: { "X-CSRFToken": csrf() } });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || data.detail || "تعذر تحميل كشف الحساب.");
  return data as T;
}
const money = (value: string) => new Intl.NumberFormat("ar-EG", { style: "currency", currency: "EGP" }).format(Number(value || 0));

export default function PartyBalances() {
  const [kind, setKind] = useState<"customers" | "suppliers">("customers");
  const [rows, setRows] = useState<BalanceRow[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const load = useCallback(async () => {
    setBusy(true); setError("");
    try { setRows(await api<BalanceRow[]>(`/api/party-balances/?type=${kind}`)); }
    catch (e) { setError(e instanceof Error ? e.message : "تعذر تحميل الأرصدة."); }
    finally { setBusy(false); }
  }, [kind]);
  useEffect(() => { void load(); }, [load]);
  const customer = kind === "customers";
  const total = rows.reduce((sum, row) => sum + Number(row.balance_due || 0), 0);
  return <section className="panel">
    <div className="panel-head"><div><span className="eyebrow">PARTY SUBLEDGER</span><h2>أرصدة الفواتير المستحقة</h2><p>الأرصدة الناتجة عن فواتير البيع والشراء المرحلة، منفصلة عن أرصدة المرتجعات.</p></div><button className="secondary" disabled={busy} onClick={() => void load()}>تحديث ↻</button></div>
    <div className="quick-actions">
      <button className={customer ? "chosen" : ""} onClick={() => setKind("customers")}>مديونيات العملاء</button>
      <button className={!customer ? "chosen" : ""} onClick={() => setKind("suppliers")}>مستحقات الموردين</button>
    </div>
    {error && <div className="alert">{error}</div>}
    <div className="stats"><article><span>{customer ? "إجمالي مديونية العملاء" : "إجمالي مستحقات الموردين"}</span><strong>{money(String(total))}</strong><small>{rows.length} طرف</small></article></div>
    <div className="table-wrap"><table><thead><tr><th>الكود</th><th>{customer ? "العميل" : "المورد"}</th><th>الرصيد المستحق</th></tr></thead><tbody>
      {rows.map(row => <tr key={customer ? row.customer_id : row.supplier_id}><td>{customer ? row.customer_code : row.supplier_code}</td><td>{customer ? row.customer_name : row.supplier_name}</td><td><b>{money(row.balance_due)}</b></td></tr>)}
      {!rows.length && <tr><td colSpan={3} className="empty">{busy ? "جارٍ التحميل..." : "لا توجد أرصدة مسجلة."}</td></tr>}
    </tbody></table></div>
  </section>;
}
