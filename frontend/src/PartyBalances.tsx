import { useCallback, useEffect, useState } from "react";
import { matchesSearch } from "./search";

type LedgerRow = { id: number; transaction_type: string; debit: string; credit: string; reference_no: string; created_at: string; invoice_no: string | null };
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

export default function PartyBalances({ allowedTypes = ["customers", "suppliers"] }: { allowedTypes?: ("customers" | "suppliers")[] }) {
  const [kind, setKind] = useState<"customers" | "suppliers">(allowedTypes[0] || "customers");
  useEffect(() => { if (!allowedTypes.includes(kind)) setKind(allowedTypes[0] || "customers"); }, [allowedTypes, kind]);
  const [rows, setRows] = useState<BalanceRow[]>([]);
  const [busy, setBusy] = useState(false);
  const [selected, setSelected] = useState<{ id: number; name: string } | null>(null);
  const [ledger, setLedger] = useState<LedgerRow[]>([]);
  const [query,setQuery] = useState("");
  const [ledgerQuery,setLedgerQuery] = useState("");
  const [error, setError] = useState("");
  const load = useCallback(async () => {
    setBusy(true); setError("");
    try { setRows(await api<BalanceRow[]>(`/api/party-balances/?type=${kind}`)); }
    catch (e) { setError(e instanceof Error ? e.message : "تعذر تحميل الأرصدة."); }
    finally { setBusy(false); }
  }, [kind]);
  useEffect(() => { void load(); }, [load]);
  const customer = kind === "customers";
  const openStatement = async (row: BalanceRow) => {
    const id = Number(customer ? row.customer_id : row.supplier_id);
    const name = String(customer ? row.customer_name : row.supplier_name);
    setSelected({ id, name }); setError("");
    try { setLedger(await api<LedgerRow[]>(`/api/party-ledger/?type=${kind}&party_id=${id}`)); }
    catch (e) { setError(e instanceof Error ? e.message : "تعذر تحميل كشف الحساب."); }
  };
  const total = rows.reduce((sum, row) => sum + Number(row.balance_due || 0), 0);
  return <section className="panel">
    <div className="panel-head"><div><span className="eyebrow">PARTY SUBLEDGER</span><h2>أرصدة الفواتير المستحقة</h2><p>الأرصدة الناتجة عن فواتير البيع والشراء المرحلة، منفصلة عن أرصدة المرتجعات.</p></div><button className="secondary" disabled={busy} onClick={() => void load()}>تحديث ↻</button></div>
    {allowedTypes.length > 1 && <div className="quick-actions">
      <button className={customer ? "chosen" : ""} onClick={() => setKind("customers")}>مديونيات العملاء</button>
      <button className={!customer ? "chosen" : ""} onClick={() => setKind("suppliers")}>مستحقات الموردين</button>
    </div>}
    {error && <div className="alert">{error}</div>}
    <div className="stats"><article><span>{customer ? "إجمالي مديونية العملاء" : "إجمالي مستحقات الموردين"}</span><strong>{money(String(total))}</strong><small>{rows.length} طرف</small></article></div>
    {selected && <section className="panel"><div className="panel-head"><div><h3>كشف حساب: {selected.name}</h3><p>الحركات المرحلة المرتبطة بالفواتير.</p></div><button className="secondary" onClick={() => setSelected(null)}>رجوع للأرصدة</button></div><input aria-label="بحث في كشف الحساب" placeholder="بحث في كشف الحساب..." value={ledgerQuery} onChange={e=>setLedgerQuery(e.target.value)}/><div className="table-wrap"><table><thead><tr><th>التاريخ</th><th>نوع الحركة</th><th>رقم الفاتورة</th><th>المرجع</th><th>مدين</th><th>دائن</th></tr></thead><tbody>{ledger.filter(row=>matchesSearch(row,ledgerQuery)).map(row => <tr key={row.id}><td>{new Date(row.created_at).toLocaleString("ar-EG")}</td><td>{row.transaction_type}</td><td>{row.invoice_no || "—"}</td><td>{row.reference_no}</td><td>{money(row.debit)}</td><td>{money(row.credit)}</td></tr>)}{!ledger.length && <tr><td colSpan={6} className="empty">لا توجد حركات.</td></tr>}</tbody></table></div></section>}
<input aria-label="بحث شامل" placeholder="بحث شامل..." value={query} onChange={e=>setQuery(e.target.value)}/>
    <div className="table-wrap"><table><thead><tr><th>الكود</th><th>{customer ? "العميل" : "المورد"}</th><th>الرصيد المستحق</th></tr></thead><tbody>
      {rows.filter(row=>matchesSearch(row,query)).map(row => <tr key={customer ? row.customer_id : row.supplier_id}><td>{customer ? row.customer_code : row.supplier_code}</td><td>{customer ? row.customer_name : row.supplier_name}</td><td><b>{money(row.balance_due)}</b> <button className="small-primary" onClick={() => void openStatement(row)}>كشف الحساب</button></td></tr>)}
      {!rows.length && <tr><td colSpan={3} className="empty">{busy ? "جارٍ التحميل..." : "لا توجد أرصدة مسجلة."}</td></tr>}
    </tbody></table></div>
  </section>;
}
