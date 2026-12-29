import { useCallback, useEffect, useState } from "react";
import { matchesSearch } from "./search";
import InvoiceExchangePanel from "./InvoiceExchangePanel";
import InvoiceCorrectionPanel from "./InvoiceCorrectionPanel";

type Option = { id: number; code: string; name: string; branch_id?: number; model?: string; default_sale_price?: string | null; default_cost_price?: string | null };
type InvoiceRow = { id: number; invoice_no: string; invoice_type: "sales" | "purchase"; invoice_date: string; status: string; party_name: string; party_id: number; branch_id: number; warehouse_id: number; branch_name: string; total_amount: string; line_count: number; lines: Array<{item_id:number;quantity:string;price:string}> };
type Line = { item_id: string; quantity: string; price: string };
function csrf() { return document.cookie.split("; ").find(x => x.startsWith("csrftoken="))?.split("=")[1] || ""; }
async function api<T>(url: string, options: RequestInit = {}): Promise<T> {
  const headers = new Headers(options.headers || {});
  if (options.body) headers.set("Content-Type", "application/json");
  if (options.method && options.method !== "GET") headers.set("X-CSRFToken", csrf());
  const response = await fetch(url, { ...options, headers, credentials: "same-origin" });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || data.detail || "تعذر تنفيذ العملية.");
  return data as T;
}
const today = () => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,"0")}-${String(d.getDate()).padStart(2,"0")}`; };
const money = (v: string) => new Intl.NumberFormat("ar-EG", { style:"currency", currency:"EGP" }).format(Number(v || 0));
const defaultInvoicePrice = (item: Option | undefined, kind: "sales" | "purchase") => {
  const value = kind === "sales" ? item?.default_sale_price : item?.default_cost_price;
  if (value == null) return "";
  const numeric = Number(value);
  return Number.isFinite(numeric)
    ? (Math.round((numeric + Number.EPSILON) * 100) / 100).toFixed(2)
    : "";
};

export default function Invoices() {
  const [kind,setKind] = useState<"sales"|"purchase">("sales");
  const [rows,setRows] = useState<InvoiceRow[]>([]);
  const [customers,setCustomers] = useState<Option[]>([]);
  const [suppliers,setSuppliers] = useState<Option[]>([]);
  const [branches,setBranches] = useState<Option[]>([]);
  const [warehouses,setWarehouses] = useState<Option[]>([]);
  const [items,setItems] = useState<Option[]>([]);
  const [partyId,setPartyId] = useState("");
  const [branchId,setBranchId] = useState("");
  const [warehouseId,setWarehouseId] = useState("");
  const [invoiceDate,setInvoiceDate] = useState(today());
  const [lines,setLines] = useState<Line[]>([{item_id:"",quantity:"1",price:""}]);
  const [busy,setBusy] = useState(false);
  const [editingId,setEditingId] = useState<number|null>(null);
  const [query,setQuery] = useState("");
  const [error,setError] = useState("");
  const [notice,setNotice] = useState("");
  const [exchangeInvoice,setExchangeInvoice] = useState<InvoiceRow|null>(null);
  const [correctionInvoice,setCorrectionInvoice] = useState<InvoiceRow|null>(null);
  const load = useCallback(async () => {
    const [list,cs,ss,bs,it] = await Promise.all([
      api<InvoiceRow[]>(`/api/invoice-management/?type=${kind}`),
      api<Option[]>("/api/master-data/customers/"), api<Option[]>("/api/master-data/suppliers/"),
      api<Option[]>("/api/master-data/branches/"), api<Option[]>("/api/master-data/items/")
    ]);
    setRows(list); setCustomers(cs); setSuppliers(ss); setBranches(bs); setItems(it);
  },[kind]);
  useEffect(()=>{ void load().catch(e=>setError(e instanceof Error?e.message:"تعذر تحميل الفواتير.")); },[load]);
  useEffect(()=>{
    if(!branchId){setWarehouses([]);setWarehouseId("");return;}
    void api<Option[]>(`/api/master-data/warehouses/?branch_id=${branchId}`).then(setWarehouses).catch(()=>setWarehouses([]));
  },[branchId]);
  const postDraft = async (row: InvoiceRow) => {
    if (!window.confirm(`تأكيد ترحيل الفاتورة ${row.invoice_no}؟ سيتم تحديث رصيد المخزون.`)) return;
    setBusy(true); setError(""); setNotice("");
    try {
      const token = typeof crypto !== "undefined" && crypto.randomUUID
        ? crypto.randomUUID() : `${Date.now()}-${Math.random().toString(36).slice(2)}`;
      await api(`/api/invoice-management/${row.invoice_type}/${row.id}/post/`, {
        method: "POST", body: JSON.stringify({ idempotency_key: token })
      });
      setNotice(`تم ترحيل الفاتورة ${row.invoice_no} وتسجيل حركة المخزون.`);
      await load();
    } catch (e) { setError(e instanceof Error ? e.message : "تعذر ترحيل الفاتورة."); }
    finally { setBusy(false); }
  };
  const cancelDraft = async (row: InvoiceRow) => {
    if (!window.confirm(`تأكيد إلغاء المسودة ${row.invoice_no}؟`)) return;
    setBusy(true); setError(""); setNotice("");
    try {
      await api(`/api/invoice-management/${row.invoice_type}/${row.id}/cancel/`, { method: "POST", body: JSON.stringify({}) });
      setNotice(`تم إلغاء المسودة ${row.invoice_no}. لم يتم إنشاء أي حركة مخزنية أو مالية لها.`);
      await load();
    } catch (e) { setError(e instanceof Error ? e.message : "تعذر إلغاء المسودة."); }
    finally { setBusy(false); }
  };
  const editDraft = async (row: InvoiceRow) => {
    setBusy(true); setError(""); setNotice("");
    try {
      const availableWarehouses = await api<Option[]>(`/api/master-data/warehouses/?branch_id=${row.branch_id}`);
      setKind(row.invoice_type);
      setPartyId(String(row.party_id));
      setBranchId(String(row.branch_id));
      setWarehouses(availableWarehouses);
      setWarehouseId(String(row.warehouse_id));
      setInvoiceDate(row.invoice_date);
      setLines(row.lines.map(line=>({item_id:String(line.item_id),quantity:line.quantity,price:line.price})));
      setEditingId(row.id);
      setNotice(`تعديل مسودة ${row.invoice_no}. لن تتغير الأرصدة أو المخزون قبل الترحيل.`);
    } catch(e) { setError(e instanceof Error?e.message:"تعذر تحميل بيانات المسودة للتعديل."); }
    finally { setBusy(false); }
  };
  const stopEditing = () => {
    setEditingId(null); setPartyId(""); setBranchId(""); setWarehouseId("");
    setInvoiceDate(today()); setLines([{item_id:"",quantity:"1",price:""}]);
  };
  const total = lines.reduce((sum,line)=>sum+(Number(line.quantity)||0)*(Number(line.price)||0),0);
  const save = async () => {
    setBusy(true);setError("");setNotice("");
    try {
      const common = {
        invoice_date:invoiceDate, branch_id:Number(branchId), warehouse_id:Number(warehouseId),
        lines:lines.map(x=>({item_id:Number(x.item_id),quantity:x.quantity,[kind==="sales"?"unit_price":"unit_cost"]:x.price}))
      };
      if (editingId !== null) {
        const edited = await api<{invoice_no:string;total_amount:string}>(`/api/invoice-management/${kind}/${editingId}/`, {
          method:"PUT", body:JSON.stringify({...common,party_id:Number(partyId),currency_code:"EGP"})
        });
        setNotice(`تم حفظ تعديلات المسودة ${edited.invoice_no}. الإجمالي ${money(edited.total_amount)}`);
      } else {
        const created=await api<{invoice_no:string;total_amount:string}>("/api/invoice-management/",{
          method:"POST",body:JSON.stringify({
            invoice_type:kind,...common,
            ...(kind==="sales"?{customer_id:Number(partyId)}:{supplier_id:Number(partyId)})
          })
        });
        setNotice(`تم إنشاء المسودة ${created.invoice_no} بنجاح. الإجمالي ${money(created.total_amount)}`);
      }
      setEditingId(null);
      setPartyId("");setBranchId("");setWarehouseId("");setInvoiceDate(today());setLines([{item_id:"",quantity:"1",price:""}]);
      await load();
    } catch(e){setError(e instanceof Error?e.message:"تعذر حفظ الفاتورة.");}
    finally{setBusy(false);}
  };
  return <section className="panel">
    <div className="panel-head"><div><span className="eyebrow">INVOICE ENTRY</span><h2>إدارة فواتير المبيعات والمشتريات</h2><p>إنشاء مسودات فواتير بأرقام تلقائية. لا يتم ترحيل المخزون أو الأرصدة من المسودة.</p></div></div>
    <div className="quick-actions">
      <button className={kind==="sales"?"chosen":""} disabled={editingId!==null||busy} onClick={()=>{if(kind!=="sales")setLines([{item_id:"",quantity:"1",price:""}]);setKind("sales");}}>فواتير المبيعات</button>
      <button className={kind==="purchase"?"chosen":""} disabled={editingId!==null||busy} onClick={()=>{if(kind!=="purchase")setLines([{item_id:"",quantity:"1",price:""}]);setKind("purchase");}}>فواتير المشتريات</button>
    </div>
    {error&&<div className="alert">{error}<button onClick={()=>setError("")}>إغلاق</button></div>}
    {notice&&<div className="notice">{notice}</div>}
    <h3>{editingId!==null?"تعديل مسودة فاتورة":"إنشاء فاتورة جديدة"}</h3>
    <p className="muted">رقم الفاتورة يتم إنشاؤه تلقائيًا عند الحفظ.</p>
    <div className="form-grid">
      <label>{kind==="sales"?"العميل":"المورد"}<select value={partyId} onChange={e=>setPartyId(e.target.value)}><option value="">— اختر —</option>{(kind==="sales"?customers:suppliers).map(x=><option key={x.id} value={x.id}>{x.code} · {x.name}{x.model ? ` · ${x.model}` : ""}</option>)}</select></label>
      <label>الفرع<select value={branchId} onChange={e=>setBranchId(e.target.value)}><option value="">— اختر —</option>{branches.map(x=><option key={x.id} value={x.id}>{x.code} · {x.name}</option>)}</select></label>
      <label>{kind==="purchase"?"مخزن الاستلام":"مخزن الصرف"}<select value={warehouseId} onChange={e=>setWarehouseId(e.target.value)}><option value="">— اختر —</option>{warehouses.map(x=><option key={x.id} value={x.id}>{x.code} · {x.name}</option>)}</select></label>
      <label>تاريخ الفاتورة<input type="date" value={invoiceDate} onChange={e=>setInvoiceDate(e.target.value)}/></label>
    </div>
    <h3>الأصناف</h3>
    {lines.map((line,index)=><div className="form-grid invoice-line" key={index}>
      <label>الصنف<select value={line.item_id} onChange={e=>setLines(p=>p.map((x,i)=>i===index?{...x,item_id:e.target.value,price:defaultInvoicePrice(items.find(item=>String(item.id)===e.target.value),kind)}:x))}><option value="">— اختر الصنف —</option>{items.map(x=><option key={x.id} value={x.id}>{x.code} · {x.name}{(kind==="sales"?x.default_sale_price:x.default_cost_price)!=null?` · ${money((kind==="sales"?x.default_sale_price:x.default_cost_price)!)}`:" · السعر غير محدد"}</option>)}</select></label>
      <label>الكمية<input type="number" min="0.001" step="0.001" value={line.quantity} onChange={e=>setLines(p=>p.map((x,i)=>i===index?{...x,quantity:e.target.value}:x))}/></label>
      <label>{kind==="sales"?"سعر البيع":"تكلفة الوحدة"}<input type="number" min="0" step="0.01" value={line.price} onChange={e=>setLines(p=>p.map((x,i)=>i===index?{...x,price:e.target.value}:x))}/></label>
      <button className="secondary" disabled={lines.length===1} onClick={()=>setLines(p=>p.filter((_,i)=>i!==index))}>حذف السطر</button>
    </div>)}
    <div className="quick-actions"><button className="secondary" onClick={()=>setLines(p=>[...p,{item_id:"",quantity:"1",price:""}])}>إضافة صنف</button><strong>الإجمالي: {money(String(total))}</strong><button className="primary" disabled={busy||!partyId||!branchId||!warehouseId||lines.some(x=>!x.item_id||Number(x.quantity)<=0||x.price.trim()===""||!Number.isFinite(Number(x.price))||Number(x.price)<0)} onClick={()=>void save()}>{busy?"جارٍ الحفظ...":editingId!==null?"حفظ التعديلات":"حفظ كمسودة"}</button>{editingId!==null&&<button className="secondary" disabled={busy} onClick={stopEditing}>إلغاء التعديل</button>}</div>
    <div className="panel-head"><div><h3>الفواتير المسجلة</h3><p>{rows.length} فاتورة</p></div></div>
<input aria-label="بحث شامل" placeholder="بحث شامل..." value={query} onChange={e=>setQuery(e.target.value)}/>
    <div className="table-wrap"><table><thead><tr><th>رقم الفاتورة</th><th>{kind==="sales"?"العميل":"المورد"}</th><th>الفرع</th><th>التاريخ</th><th>عدد الأصناف</th><th>الإجمالي</th><th>الحالة</th><th>إجراء</th></tr></thead><tbody>
      {rows.filter(x=>matchesSearch(x,query)).map(x=><tr key={x.id}><td><b>{x.invoice_no}</b></td><td>{x.party_name}</td><td>{x.branch_name}</td><td>{x.invoice_date}</td><td>{x.line_count}</td><td>{money(x.total_amount)}</td><td><span className="status">{x.status==="draft"?"مسودة":x.status==="posted"?"مرحّلة":"ملغاة"}</span></td><td>{x.status==="draft"?<div className="quick-actions"><button className="secondary" disabled={busy} onClick={()=>void editDraft(x)}>تعديل</button><button className="primary" disabled={busy} onClick={()=>void postDraft(x)}>ترحيل</button><button className="secondary" disabled={busy} onClick={()=>void cancelDraft(x)}>إلغاء المسودة</button></div>:x.status==="posted"?<div className="quick-actions"><button className="secondary" disabled={busy} onClick={()=>setCorrectionInvoice(x)}>تصحيح الكمية والسعر</button><button className="secondary" disabled={busy} onClick={()=>setExchangeInvoice(x)}>مقايضة بضاعة + نقد</button></div>:"—"}</td></tr>)}
      {!rows.length&&<tr><td colSpan={8} className="empty">لا توجد فواتير مسجلة.</td></tr>}
    </tbody></table></div>
    {correctionInvoice&&<InvoiceCorrectionPanel invoice={correctionInvoice} onClose={()=>setCorrectionInvoice(null)} onChanged={()=>{void load();}}/>}
    {exchangeInvoice&&<InvoiceExchangePanel
      invoice={exchangeInvoice}
      items={items}
      onClose={()=>setExchangeInvoice(null)}
      onChanged={()=>{void load();}}
    />}
  </section>;
}
