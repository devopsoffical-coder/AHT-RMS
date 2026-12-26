import { useCallback, useEffect, useState } from "react";

type Kind = "items" | "customers" | "suppliers" | "branches" | "warehouses" | "categories" | "units";
type Row = Record<string, string | number | boolean | number[] | null>;
const sections: { id: Kind; label: string }[] = [
  { id: "items", label: "الأصناف" }, { id: "customers", label: "العملاء" },
  { id: "suppliers", label: "الموردون" }, { id: "branches", label: "الفروع" },
  { id: "warehouses", label: "المخازن" }, { id: "categories", label: "تصنيفات الأصناف" },
  { id: "units", label: "الوحدات" },
];
const empty = (kind: Kind): Row => kind === "items" ? { code: "", barcode: "", model: "", name: "", category_id: "", unit_id: "", track_lot: false, warranty_months: "", default_sale_price: "", default_cost_price: "", consumption_date_basis: "invoice", supplier_ids: [] }
  : kind === "customers" ? { code: "", name: "", phone: "", address: "", opening_balance: "0" }
  : kind === "suppliers" ? { code: "", name: "", phone: "", address: "" }
  : kind === "branches" ? { code: "", name: "" }
  : kind === "warehouses" ? { branch_id: "", code: "", name: "" }
  : kind === "categories" ? { name: "" } : { code: "", name: "" };
const fields: Record<Kind, { key: string; label: string; type?: string; required?: boolean }[]> = {
  items: [{key:"name",label:"اسم الصنف",required:true},{key:"barcode",label:"الباركود"},{key:"model",label:"الطراز"},{key:"category_id",label:"التصنيف",type:"category"},{key:"unit_id",label:"وحدة القياس",type:"unit",required:true},{key:"default_sale_price",label:"سعر البيع الافتراضي",type:"number"},{key:"default_cost_price",label:"سعر التكلفة المرجعي",type:"number"},{key:"warranty_months",label:"مدة الضمان (1–36 شهرًا)",type:"number"},{key:"consumption_date_basis",label:"حساب الاستهلاك من",type:"basis"},{key:"supplier_ids",label:"الشركات المرتبطة",type:"suppliers"},{key:"track_lot",label:"تتبع التشغيلة",type:"checkbox"}],
  customers: [{key:"name",label:"اسم العميل",required:true},{key:"phone",label:"رقم الهاتف"},{key:"address",label:"العنوان"},{key:"opening_balance",label:"مديونية افتتاحية (مستحق على العميل)",type:"number"}],
  suppliers: [{key:"name",label:"اسم المورد",required:true},{key:"phone",label:"رقم الهاتف"},{key:"address",label:"العنوان"}],
  branches: [{key:"name",label:"اسم الفرع",required:true}],
  warehouses: [{key:"branch_id",label:"الفرع",type:"branch",required:true},{key:"name",label:"اسم المخزن",required:true}],
  categories: [{key:"name",label:"اسم التصنيف",required:true}],
  units: [{key:"name",label:"اسم الوحدة",required:true}],
};
function localDate() { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,"0")}-${String(d.getDate()).padStart(2,"0")}`; }
function token() { return document.cookie.split("; ").find(x => x.startsWith("csrftoken="))?.split("=")[1] || ""; }
async function request<T>(url: string, options: RequestInit = {}): Promise<T> {
  const headers = new Headers(options.headers || {});
  if (options.body) headers.set("Content-Type", "application/json");
  if (options.method && options.method !== "GET") headers.set("X-CSRFToken", token());
  const response = await fetch(url, { ...options, headers, credentials: "same-origin" });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || data.detail || "تعذر تنفيذ العملية.");
  return data as T;
}
type Tier = { month_number: number; value_type: "percent" | "fixed"; value: string };
type Policy = { id: number; item_id: number; is_active: boolean; effective_from: string; tiers: Tier[] };
function ItemConsumptionEditor({ itemId, warranty }: { itemId: number; warranty: number }) {
  const [policy, setPolicy] = useState<Policy | null>(null);
  const [tiers, setTiers] = useState<Tier[]>([]);
  const [effective, setEffective] = useState(localDate());
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const count = Math.min(warranty || 12, 12);
  const load = useCallback(async () => {
    const rows = await request<Policy[]>("/api/consumption-policies/");
    const current = rows.find(p => p.item_id === itemId && p.is_active) || null;
    setPolicy(current);
    setTiers(Array.from({length:count}, (_,i) => current?.tiers.find(t => t.month_number === i+1) || {month_number:i+1,value_type:"percent",value:"0"}));
    setEffective(current?.effective_from || localDate());
  }, [itemId,count]);
  useEffect(() => { setError(""); void load().catch(e=>setError(e.message)); }, [load]);
  const save = async () => {
    setBusy(true); setError("");
    try {
      await request("/api/consumption-policies/", {method:"POST",body:JSON.stringify({item_id:itemId,effective_from:effective,tiers})});
      await load();
    } catch(e) { setError(e instanceof Error ? e.message : "تعذر حفظ شرائح الاستهلاك."); }
    finally { setBusy(false); }
  };
  return <div className="panel"><h3>إعداد استهلاك الصنف</h3>
    <p>عدّل نسبة أو قيمة كل شهر. بعد الشهر 12 يكون الإدخال يدويًا. القيم غير المعدلة تظل صفرًا.</p>
    {error && <div className="alert">{error}</div>}
    <label>تاريخ سريان الإعداد<input type="date" value={effective} onChange={e=>setEffective(e.target.value)}/></label>
    <div className="table-wrap"><table><thead><tr><th>الشهر</th><th>نوع الاستهلاك</th><th>القيمة</th></tr></thead><tbody>
      {tiers.map((tier,i)=><tr key={tier.month_number}><td>{tier.month_number}</td><td><select value={tier.value_type} onChange={e=>setTiers(old=>old.map((t,j)=>j===i?{...t,value_type:e.target.value as Tier["value_type"]}:t))}><option value="percent">نسبة %</option><option value="fixed">قيمة ثابتة</option></select></td><td><input aria-label={`قيمة الشهر ${tier.month_number}`} type="number" min="0" max={tier.value_type==="percent"?100:undefined} step="any" value={tier.value} onChange={e=>setTiers(old=>old.map((t,j)=>j===i?{...t,value:e.target.value}:t))}/></td></tr>)}
    </tbody></table></div>
    <button className="primary" disabled={busy || !effective} onClick={()=>void save()}>حفظ إعدادات الاستهلاك</button>
    {policy && <p className="muted">الإعداد الحالي يبدأ من {policy.effective_from}</p>}
  </div>;
}
function ItemCompanies({ suppliers, selected, onChange }: { suppliers: Row[]; selected: number[]; onChange: (ids: number[]) => void }) {
  const [query, setQuery] = useState("");
  const [choice, setChoice] = useState("");
  const available = suppliers.filter(s => !selected.includes(Number(s.id)) && String(s.name).toLowerCase().includes(query.trim().toLowerCase()));
  const names = new Map(suppliers.map(s => [Number(s.id), String(s.name)]));
  const add = () => {
    const id = Number(choice);
    if (choice && available.some(s => Number(s.id) === id)) {
      onChange([...selected, id]);
      setChoice("");
      setQuery("");
    }
  };
  return <div role="group" aria-label="الشركات المرتبطة بالصنف" style={{border:"1px solid #7776",borderRadius:8,padding:12,display:"grid",gap:8,alignContent:"start"}}>
    <div style={{display:"flex",justifyContent:"space-between",gap:8}}><strong>الشركات المرتبطة</strong><span className="muted">{selected.length} شركات</span></div>
    <input aria-label="بحث عن شركة" placeholder="ابحث عن شركة..." value={query} onChange={e=>{setQuery(e.target.value);setChoice("");}}/>
    <div style={{display:"flex",gap:8}}>
      <select aria-label="اختر شركة" value={choice} onChange={e=>setChoice(e.target.value)} style={{minWidth:0,flex:1}}>
        <option value="">{available.length ? "اختر الشركة" : "لا توجد شركات متاحة"}</option>
        {available.map(s=><option key={String(s.id)} value={String(s.id)}>{String(s.name)}</option>)}
      </select>
      <button type="button" className="secondary" disabled={!choice} onClick={add}>+ إضافة</button>
    </div>
    <div style={{maxHeight:160,overflowY:"auto",border:"1px solid #7774",borderRadius:6}}>
      {!selected.length && <p className="muted" style={{padding:8,margin:0}}>لم تتم إضافة شركات.</p>}
      {selected.map(id=><div key={id} style={{display:"flex",alignItems:"center",justifyContent:"space-between",gap:8,padding:8,borderBottom:"1px solid #7773"}}>
        <span>{names.get(id) || "شركة غير نشطة (#"+id+")"}</span>
        <button type="button" className="secondary" aria-label={"إزالة "+(names.get(id)||id)} onClick={()=>onChange(selected.filter(x=>x!==id))}>إزالة</button>
      </div>)}
    </div>
    {!suppliers.length && <span className="muted">أضف شركة من البيانات الأساسية أولًا.</span>}
  </div>;
}
export default function MasterData() {
  const [kind, setKind] = useState<Kind>("items");
  const [rows, setRows] = useState<Row[]>([]);
  const [branches, setBranches] = useState<Row[]>([]);
  const [categories, setCategories] = useState<Row[]>([]);
  const [units, setUnits] = useState<Row[]>([]);
  const [suppliers, setSuppliers] = useState<Row[]>([]);
  const [form, setForm] = useState<Row>(empty("items"));
  const [editing, setEditing] = useState<number | null>(null);
  const [includeInactive, setIncludeInactive] = useState(false);
  const [search, setSearch] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const load = useCallback(async () => {
    try {
      const suffix = includeInactive ? "?include_inactive=1" : "";
      const data = await request<Row[]>(`/api/master-data/${kind}/${suffix}`);
      setRows(data);
    } catch (e) { setError(e instanceof Error ? e.message : "تعذر تحميل البيانات."); }
  }, [kind, includeInactive]);
  useEffect(() => { setForm(empty(kind)); setEditing(null); setSearch(""); setNotice(""); setError(""); void load(); }, [kind, load]);
  useEffect(() => {
    void Promise.all([
      request<Row[]>("/api/master-data/branches/"),
      request<Row[]>("/api/master-data/categories/"),
      request<Row[]>("/api/master-data/units/"),
      request<Row[]>("/api/master-data/suppliers/"),
    ]).then(([b,c,u,s]) => { setBranches(b); setCategories(c); setUnits(u); setSuppliers(s); }).catch(() => undefined);
  }, []);
  const save = async () => {
    setBusy(true); setError(""); setNotice("");
    try {
      const url = editing === null ? `/api/master-data/${kind}/` : `/api/master-data/${kind}/${editing}/`;
      await request(url, { method: editing === null ? "POST" : "PATCH", body: JSON.stringify(form) });
      setNotice(editing === null ? "تمت إضافة السجل بنجاح." : "تم حفظ التعديلات بنجاح.");
      setForm(empty(kind)); setEditing(null); await load();
      if (kind === "suppliers") { setSuppliers(await request<Row[]>("/api/master-data/suppliers/")); }
      if (["branches","categories","units"].includes(kind)) {
        const [b,c,u] = await Promise.all([request<Row[]>("/api/master-data/branches/"),request<Row[]>("/api/master-data/categories/"),request<Row[]>("/api/master-data/units/")]);
        setBranches(b); setCategories(c); setUnits(u);
      }
    } catch (e) { setError(e instanceof Error ? e.message : "تعذر حفظ البيانات."); }
    finally { setBusy(false); }
  };
  const deactivate = async (id: number) => {
    if (!window.confirm("سيتم إيقاف السجل دون حذف الحركات أو المستندات المرتبطة به. هل تريد المتابعة؟")) return;
    setBusy(true); setError("");
    try { await request(`/api/master-data/${kind}/${id}/`, { method: "DELETE" }); setNotice("تم إيقاف السجل مع الاحتفاظ بتاريخه."); await load(); }
    catch (e) { setError(e instanceof Error ? e.message : "تعذر إيقاف السجل."); }
    finally { setBusy(false); }
  };
  const reactivate = async (id: number) => {
    setBusy(true); setError("");
    try { await request(`/api/master-data/${kind}/${id}/`, { method: "PATCH", body: JSON.stringify({ is_active: true }) }); setNotice("تمت إعادة تنشيط السجل."); await load(); }
    catch (e) { setError(e instanceof Error ? e.message : "تعذرت إعادة التنشيط."); }
    finally { setBusy(false); }
  };
  const edit = (row: Row) => {
    setEditing(Number(row.id));
    const next = { ...row };
    delete next.id; delete next.branch_name; delete next.category_name; delete next.unit_name; delete next.is_active;
    setForm(next);
  };
  const visible = rows.filter(row => !search || Object.values(row).some(value => String(value ?? "").toLowerCase().includes(search.toLowerCase())));
  const valueLabel = (row: Row, key: string) => key === "branch_id" ? (row.branch_name || branches.find(x => x.id === row.branch_id)?.name || row.branch_id)
    : key === "category_id" ? (row.category_name || categories.find(x => x.id === row.category_id)?.name || "—")
    : key === "unit_id" ? (row.unit_name || units.find(x => x.id === row.unit_id)?.name || "—")
    : key === "supplier_ids" ? (Array.isArray(row[key]) ? (row[key] as number[]).map(id => String(suppliers.find(s => Number(s.id) === id)?.name || id)).join("، ") || "—" : "—")
    : key === "consumption_date_basis" ? (row[key] === "production" ? "تاريخ الإنتاج" : "تاريخ الفاتورة")
    : key === "is_active" ? (row.is_active ? "نشط" : "متوقف")
    : key === "track_lot" ? (row.track_lot ? "نعم" : "لا") : String(row[key] ?? "—");
  return <section className="panel">
    <div className="panel-head"><div><span className="eyebrow">MASTER DATA</span><h2>إدارة البيانات الأساسية</h2><p>إضافة وتعديل بيانات التشغيل من داخل التطبيق. الإيقاف يحافظ على السجلات التاريخية.</p></div></div>
    <div className="quick-actions">{sections.map(section => <button key={section.id} className={kind === section.id ? "chosen" : ""} onClick={() => setKind(section.id)}>{section.label}</button>)}</div>
    {error && <div className="alert">{error}<button onClick={() => setError("")}>إغلاق</button></div>}
    {notice && <div className="notice">{notice}</div>}
    <h3>{editing === null ? "إضافة سجل جديد" : `تعديل السجل رقم ${editing}`}</h3>
    {kind !== "categories" && <p className="muted">سيتم إنشاء الكود تلقائيًا عند الحفظ، ولا تحتاج إلى إدخاله يدويًا.</p>}
    <div className="form-grid">
      {fields[kind].map(field => <div key={field.key} style={{display:"grid",gap:7,color:"#9eafc3",fontSize:11}}><label htmlFor={field.key}>{field.label}</label>
        {field.type === "suppliers" ? <ItemCompanies suppliers={suppliers} selected={Array.isArray(form[field.key]) ? (form[field.key] as number[]).map(Number) : []} onChange={ids=>setForm(p=>({...p,[field.key]:ids}))}/>
        : field.type === "basis" ? <select id={field.key} value={String(form[field.key] ?? "invoice")} onChange={e => setForm(p => ({...p,[field.key]:e.target.value}))}><option value="invoice">تاريخ الفاتورة</option><option value="production">تاريخ الإنتاج</option></select>
        : field.type === "checkbox" ? <input id={field.key} type="checkbox" checked={Boolean(form[field.key])} onChange={e => setForm(p => ({...p,[field.key]:e.target.checked}))}/>
        : field.type === "category" || field.type === "unit" || field.type === "branch" ?
          <select id={field.key} required={field.required} value={String(form[field.key] ?? "")} onChange={e => setForm(p => ({...p,[field.key]:e.target.value}))}>
            <option value="">— اختر —</option>{(field.type === "category" ? categories : field.type === "unit" ? units : branches).map(option => <option key={String(option.id)} value={String(option.id)}>{String(option.code ? String(option.code) + " · " : "")}{String(option.name)}</option>)}
          </select>
        : <input id={field.key} required={field.required} type={field.type || "text"} step={field.key === "warranty_months" ? "1" : field.type === "number" ? "0.0001" : undefined} min={field.type === "number" ? (field.key === "warranty_months" ? "1" : "0") : undefined} max={field.key === "warranty_months" ? "36" : undefined} value={String(form[field.key] ?? "")} onChange={e => setForm(p => ({...p,[field.key]:e.target.value}))}/>}
      </div>)}
    </div>
    <div className="quick-actions"><button className="primary" disabled={busy} onClick={() => void save()}>{busy ? "جارٍ الحفظ..." : editing === null ? "حفظ وإضافة" : "حفظ التعديلات"}</button>
      {editing !== null && <button className="secondary" onClick={() => {setEditing(null);setForm(empty(kind));}}>إلغاء التعديل</button>}</div>
    {kind === "items" && editing !== null && <ItemConsumptionEditor key={editing} itemId={editing} warranty={Number(rows.find(r=>Number(r.id)===editing)?.warranty_months || 0)}/>}
    <div className="panel-head"><div><h3>السجلات المسجلة</h3><p>{visible.length} سجل</p></div><label className="inline-check"><input type="checkbox" checked={includeInactive} onChange={e => setIncludeInactive(e.target.checked)}/> إظهار السجلات المتوقفة</label></div>
    <div className="form-grid"><label>بحث<input value={search} onChange={e => setSearch(e.target.value)} placeholder="ابحث بالكود التلقائي أو الاسم أو الهاتف"/></label></div>
    <div className="table-wrap"><table><thead><tr>{fields[kind].filter(x=>x.type!=="checkbox").map(field=><th key={field.key}>{field.label}</th>)}<th>الحالة</th><th>الإجراءات</th></tr></thead><tbody>
      {visible.map(row=><tr key={String(row.id)}>{fields[kind].filter(x=>x.type!=="checkbox").map(field=><td key={field.key}>{valueLabel(row,field.key)}</td>)}<td>{row.is_active === false ? "متوقف" : "نشط"}{kind === "categories" || kind === "units" ? "" : ""}</td><td><button className="small-primary" onClick={()=>edit(row)}>تعديل</button>{row.is_active !== false && ["branches","warehouses","customers","suppliers","items"].includes(kind) && <button className="secondary" disabled={busy} onClick={()=>void deactivate(Number(row.id))}>إيقاف</button>}{row.is_active === false && <button className="secondary" disabled={busy} onClick={()=>void reactivate(Number(row.id))}>إعادة تنشيط</button>}</td></tr>)}
      {!visible.length && <tr><td colSpan={fields[kind].length+2} className="empty">لا توجد سجلات مطابقة.</td></tr>}
    </tbody></table></div>
  </section>;
}
