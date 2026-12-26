import { useEffect, useMemo, useState } from "react";
import { matchesSearch } from "./search";

type Party = { id: number; code: string; name: string };
type OpenInvoice = { invoice_id: number; invoice_no: string; invoice_date: string; total_amount: string; outstanding: string };
type Kind = "customers" | "suppliers";
type FinancialAccount = { id:number; code:string; name:string; account_type:"cash"|"bank"; currency_code:string; balance:string; is_active:boolean };
type SettlementRow = { id:number; voucher_no:string; settlement_date:string; amount:string; payment_method:string; reference_no:string|null; allocated_amount:string; unallocated_amount:string; party_code:string; party_name:string; status:string; account_code:string|null; account_name:string|null };
const localDate = () => { const d = new Date(); return [d.getFullYear(), String(d.getMonth()+1).padStart(2,"0"), String(d.getDate()).padStart(2,"0")].join("-"); };
function newIdempotencyToken() { return typeof crypto !== "undefined" && typeof crypto.randomUUID === "function" ? crypto.randomUUID() : `${Date.now()}-${Math.random().toString(36).slice(2)}`; }
const csrf = () => document.cookie.split("; ").find(x => x.startsWith("csrftoken="))?.split("=")[1] || "";
async function api<T>(url: string, options: RequestInit = {}): Promise<T> {
  const headers = new Headers(options.headers || {});
  if (options.body) headers.set("Content-Type", "application/json");
  if (options.method && options.method !== "GET") headers.set("X-CSRFToken", csrf());
  const response = await fetch(url, { ...options, headers, credentials: "same-origin" });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || data.detail || "تعذر تنفيذ العملية.");
  return data as T;
}
const money = (v: string | number) => new Intl.NumberFormat("ar-EG", { style:"currency", currency:"EGP" }).format(Number(v || 0));

export default function PartySettlements({ allowedTypes = ["customers", "suppliers"] }: { allowedTypes?: Kind[] }) {
  const [kind,setKind] = useState<Kind>(allowedTypes[0] || "customers");
  useEffect(() => { if (!allowedTypes.includes(kind)) setKind(allowedTypes[0] || "customers"); }, [allowedTypes, kind]);
  const [customers,setCustomers] = useState<Party[]>([]);
  const [suppliers,setSuppliers] = useState<Party[]>([]);
  const [partyId,setPartyId] = useState("");
  const [accounts,setAccounts] = useState<FinancialAccount[]>([]);
  const [accountId,setAccountId] = useState("");
  const [invoices,setInvoices] = useState<OpenInvoice[]>([]);
  const [history,setHistory] = useState<SettlementRow[]>([]);
  const [allocations,setAllocations] = useState<Record<number,string>>({});
  const [amount,setAmount] = useState("");
  const [idempotencyKey,setIdempotencyKey] = useState(()=>newIdempotencyToken());
  const [settlementDate,setSettlementDate] = useState(localDate());
  const [paymentMethod,setPaymentMethod] = useState("cash");
  const [reference,setReference] = useState("");
  const [notes,setNotes] = useState("");
  const [busy,setBusy] = useState(false);
  const [loading,setLoading] = useState(false);
  const [query,setQuery] = useState("");
  const [invoiceQuery,setInvoiceQuery] = useState("");
  const [error,setError] = useState("");
  const [success,setSuccess] = useState("");
  const parties = kind === "customers" ? customers : suppliers;
  const allocated = useMemo(() => Object.values(allocations).reduce((s,v)=>s+Number(v||0),0),[allocations]);
  const loadParties = async () => {
    const [c,s,a] = await Promise.all([
      allowedTypes.includes("customers") ? api<Party[]>("/api/master-data/customers/") : Promise.resolve([]),
      allowedTypes.includes("suppliers") ? api<Party[]>("/api/master-data/suppliers/") : Promise.resolve([]),
      api<FinancialAccount[]>("/api/financial-accounts/"),
    ]);
    setCustomers(c); setSuppliers(s); setAccounts(a); const preferred = a.find(x=>x.account_type==="cash") || a[0]; if(preferred)setAccountId(String(preferred.id));
  };
  useEffect(() => { void loadParties().catch(e=>setError(e instanceof Error?e.message:"تعذر تحميل العملاء والموردين.")); }, [allowedTypes]);
  useEffect(() => {
    api<SettlementRow[]>(`/api/party-settlements/?type=${kind}`).then(setHistory).catch(e=>setError(e instanceof Error?e.message:"تعذر تحميل السندات السابقة."));
    setPartyId(""); setInvoices([]); setAllocations({}); setSuccess(""); setError("");
  },[kind]);
  useEffect(() => {
    if (!partyId) { setInvoices([]); setAllocations({}); return; }
    let active = true;
    setLoading(true); setError("");
    api<OpenInvoice[]>(`/api/party-open-invoices/?type=${kind}&party_id=${partyId}`)
      .then(rows => { if(active){setInvoices(rows);setAllocations({});} })
      .catch(e => { if(active)setError(e instanceof Error?e.message:"تعذر تحميل الفواتير المفتوحة."); })
      .finally(()=>{if(active)setLoading(false);});
    return ()=>{active=false;};
  },[kind,partyId]);
  const reverseVoucher = async (row: SettlementRow) => {
    if (!window.confirm(`سيتم عكس السند ${row.voucher_no} وإعادة المبالغ الموزعة إلى الفواتير المفتوحة. هل تريد المتابعة؟`)) return;
    setBusy(true); setError(""); setSuccess("");
    try {
      await api(`/api/party-settlements/${row.id}/reverse/`, { method:"POST", body:JSON.stringify({}) });
      setSuccess(`تم عكس السند ${row.voucher_no} بقيد عكسي مع الاحتفاظ بسجله.`);
      setHistory(await api<SettlementRow[]>(`/api/party-settlements/?type=${kind}`));
      setAccounts(await api<FinancialAccount[]>("/api/financial-accounts/"));
      if (partyId) setInvoices(await api<OpenInvoice[]>(`/api/party-open-invoices/?type=${kind}&party_id=${partyId}`));
    } catch(e) { setError(e instanceof Error?e.message:"تعذر عكس السند."); }
    finally { setBusy(false); }
  };
  const submit = async () => {
    setBusy(true); setError(""); setSuccess("");
    try {
      if (!partyId) throw new Error("اختر العميل أو المورد أولًا.");
      if (!accountId) throw new Error("أنشئ واختر حساب خزينة أو بنك أولًا.");
      const amountValue = Number(amount);
      if (!Number.isFinite(amountValue) || amountValue <= 0 || !/^\\d+(?:\\.\\d{1,2})?$/.test(amount.trim())) {
        throw new Error("قيمة السند يجب أن تكون موجبة وبحد أقصى منزلتين عشريتين.");
      }
      const invalidAllocation = invoices.find(inv => {
        const raw = allocations[inv.invoice_id] || "";
        if (!raw) return false;
        const value = Number(raw);
        return !Number.isFinite(value) || value < 0 || !/^\\d+(?:\\.\\d{1,2})?$/.test(raw.trim()) || value > Number(inv.outstanding);
      });
      if (invalidAllocation) {
        throw new Error(`توزيع الفاتورة ${invalidAllocation.invoice_no} غير صحيح أو يتجاوز الرصيد المتبقي.`);
      }
      if (allocated > amountValue) throw new Error("إجمالي التوزيع لا يمكن أن يتجاوز قيمة السند.");
      const voucher = await api<{voucher_no:string;amount:string;allocated_amount:string;unallocated_amount:string}>("/api/party-settlements/",{
        method:"POST",
        body:JSON.stringify({
          party_type:kind, party_id:Number(partyId), financial_account_id:Number(accountId), amount, settlement_date:settlementDate,
          payment_method:paymentMethod, reference_no:reference, notes,
          idempotency_key:idempotencyKey,
          allocations:Object.entries(allocations).filter(([,v])=>Number(v)>0).map(([invoice_id,v])=>({invoice_id:Number(invoice_id),amount:v})),
        }),
      });
      setSuccess(`تم تسجيل السند ${voucher.voucher_no}. الموزع: ${money(voucher.allocated_amount)}، غير الموزع كرصيد مقدم: ${money(voucher.unallocated_amount)}.`);
      setAmount(""); setAllocations({}); setReference(""); setNotes(""); setIdempotencyKey(newIdempotencyToken());
      try {
        const refreshed = await api<OpenInvoice[]>(`/api/party-open-invoices/?type=${kind}&party_id=${partyId}`);
        setInvoices(refreshed);
        setHistory(await api<SettlementRow[]>(`/api/party-settlements/?type=${kind}`));
        setAccounts(await api<FinancialAccount[]>("/api/financial-accounts/"));
      } catch {
        setError("تم حفظ السند بنجاح، لكن تعذر تحديث بعض القوائم. اضغط تحديث الصفحة لعرض الأرصدة الجديدة.");
      }
    } catch(e) { setError(e instanceof Error?e.message:"تعذر حفظ السند."); }
    finally { setBusy(false); }
  };
  return <section className="panel">
    <div className="panel-head"><div><span className="eyebrow">RECEIPTS & PAYMENTS</span><h2>سندات القبض والصرف</h2><p>قبض من العملاء أو دفع للموردين، مع توزيع المبلغ على فاتورة واحدة أو عدة فواتير أو تسجيله كدفعة مقدمة.</p></div></div>
    {allowedTypes.length > 1 && <div className="quick-actions">
      <button className={kind==="customers"?"chosen":""} onClick={()=>{setKind("customers");setPaymentMethod("cash");const a=accounts.find(x=>x.account_type==="cash");if(a)setAccountId(String(a.id));}}>سند قبض من عميل</button>
      <button className={kind==="suppliers"?"chosen":""} onClick={()=>{setKind("suppliers");setPaymentMethod("bank_transfer");const a=accounts.find(x=>x.account_type==="bank");if(a)setAccountId(String(a.id));}}>سند دفع لمورد</button>
    </div>}
    {error && <div className="alert">{error}</div>}
    {success && <div className="notice">{success}</div>}
    <div className="form-grid">
      <label>حساب الخزينة / البنك<select value={accountId} onChange={e=>setAccountId(e.target.value)}><option value="">— اختر الحساب —</option>{accounts.map(a=><option key={a.id} value={a.id}>{a.code} · {a.name} ({a.account_type==="cash"?"خزينة":"بنك"}) — {money(a.balance)}</option>)}</select></label>
      <label>{kind==="customers"?"العميل":"المورد"}
        <select value={partyId} onChange={e=>setPartyId(e.target.value)}>
          <option value="">— اختر الطرف —</option>
          {parties.map(p=><option key={p.id} value={p.id}>{p.code} · {p.name}</option>)}
        </select>
      </label>
      <label>قيمة السند
        <input type="number" min="0.01" step="0.01" value={amount} onChange={e=>setAmount(e.target.value)} placeholder="0.00"/>
      </label>
      <label>تاريخ السند
        <input type="date" value={settlementDate} onChange={e=>setSettlementDate(e.target.value)}/>
      </label>
      <label>طريقة الدفع
        <select value={paymentMethod} onChange={e=>{const method=e.target.value;setPaymentMethod(method);const desired=method==="cash"?"cash":method==="bank_transfer"||method==="cheque"?"bank":null;const match=desired?accounts.find(a=>a.account_type===desired):null;if(match)setAccountId(String(match.id));}}>
          <option value="cash">نقدي</option><option value="bank_transfer">تحويل بنكي</option><option value="cheque">شيك</option><option value="other">أخرى</option>
        </select>
      </label>
      <label>مرجع خارجي (اختياري)<input value={reference} onChange={e=>setReference(e.target.value)} placeholder="رقم إيصال أو تحويل"/></label>
      <label>ملاحظات<textarea value={notes} onChange={e=>setNotes(e.target.value)} rows={2}/></label>
    </div>
    <div className="panel-head"><div><h3>توزيع السند على الفواتير المفتوحة</h3><p>اترك التوزيع صفرًا لتسجيل دفعة مقدمة غير موزعة.</p></div><span className="status">{money(allocated)} موزع</span></div>
    {!partyId ? <p className="empty">اختر العميل أو المورد لعرض فواتيره المرحلة غير المسددة.</p>
      : loading ? <p className="empty">جارٍ تحميل الفواتير...</p>
      : <><input aria-label="بحث في الفواتير" placeholder="بحث في الفواتير..." value={invoiceQuery} onChange={e=>setInvoiceQuery(e.target.value)}/><div className="table-wrap"><table><thead><tr><th>رقم الفاتورة</th><th>التاريخ</th><th>إجمالي الفاتورة</th><th>المتبقي</th><th>المبلغ الموزع الآن</th></tr></thead><tbody>
        {invoices.filter(inv=>matchesSearch(inv,invoiceQuery)).map(inv=><tr key={inv.invoice_id}><td>{inv.invoice_no}</td><td>{inv.invoice_date}</td><td>{money(inv.total_amount)}</td><td>{money(inv.outstanding)}</td><td><input type="number" min="0" max={inv.outstanding} step="0.01" value={allocations[inv.invoice_id]||""} onChange={e=>setAllocations(p=>({...p,[inv.invoice_id]:e.target.value}))} placeholder="0.00"/></td></tr>)}
        {!invoices.length && <tr><td colSpan={5} className="empty">لا توجد فواتير مفتوحة لهذا الطرف.</td></tr>}
      </tbody></table></div></>}
    <div className="detail-grid">
      <div><small>قيمة السند</small><b>{money(amount||0)}</b></div>
      <div><small>إجمالي التوزيع</small><b>{money(allocated)}</b></div>
      <div><small>دفعة مقدمة / غير موزع</small><b>{money(Math.max(0,Number(amount||0)-allocated))}</b></div>
    </div>
    {allocated > Number(amount||0) && <div className="alert">إجمالي التوزيع أكبر من قيمة السند.</div>}
    <button className="primary" disabled={busy || !partyId || !accountId || Number(amount)<=0 || allocated>Number(amount||0)} onClick={()=>void submit()}>{busy?"جارٍ حفظ السند...":kind==="customers"?"حفظ سند القبض وترحيله":"حفظ سند الدفع وترحيله"}</button>
    <div className="panel-head"><div><h3>آخر السندات المسجلة</h3><p>آخر 200 سند قبض أو دفع.</p></div></div>
<input aria-label="بحث شامل" placeholder="بحث شامل..." value={query} onChange={e=>setQuery(e.target.value)}/>
    <div className="table-wrap"><table><thead><tr><th>رقم السند</th><th>التاريخ</th><th>{kind==="customers"?"العميل":"المورد"}</th><th>القيمة</th><th>موزع</th><th>مقدم</th><th>حساب مالي</th><th>طريقة الدفع</th><th>الحالة</th><th>الإجراء</th></tr></thead><tbody>
      {history.filter(row=>matchesSearch(row,query)).map(row=><tr key={row.id}><td>{row.voucher_no}</td><td>{row.settlement_date}</td><td>{row.party_code} · {row.party_name}</td><td>{money(row.amount)}</td><td>{money(row.allocated_amount)}</td><td>{money(row.unallocated_amount)}</td><td>{row.account_code?`${row.account_code} · ${row.account_name}`:"—"}</td><td>{row.payment_method}</td><td>{row.status==="reversed"?"معكوس":"مرحّل"}</td><td>{row.status==="posted" && <button className="secondary" disabled={busy} onClick={()=>void reverseVoucher(row)}>عكس السند</button>}</td></tr>)}
      {!history.length && <tr><td colSpan={10} className="empty">لا توجد سندات مسجلة.</td></tr>}
    </tbody></table></div>
  </section>;
}
