import { useCallback, useEffect, useState } from "react";
import { matchesSearch } from "./search";

type Account = { id:number; code:string; name:string; account_type:"cash"|"bank"; currency_code:string; balance:string; is_active:boolean };
const csrf = () => document.cookie.split("; ").find(x => x.startsWith("csrftoken="))?.split("=")[1] || "";
async function api<T>(url:string,options:RequestInit={}):Promise<T>{
  const headers=new Headers(options.headers||{});
  if(options.body)headers.set("Content-Type","application/json");
  if(options.method&&options.method!=="GET")headers.set("X-CSRFToken",csrf());
  const response=await fetch(url,{...options,headers,credentials:"same-origin"});
  const data=await response.json().catch(()=>({}));
  if(!response.ok)throw new Error(data.error||data.detail||"تعذر تنفيذ العملية.");
  return data as T;
}
const money=(v:string)=>new Intl.NumberFormat("ar-EG",{style:"currency",currency:"EGP"}).format(Number(v||0));

export default function FinancialAccounts(){
  const [rows,setRows]=useState<Account[]>([]);
  const [name,setName]=useState("");
  const [type,setType]=useState<"cash"|"bank">("cash");
  const [opening,setOpening]=useState("0");
  const [includeInactive,setIncludeInactive]=useState(false);
  const [busy,setBusy]=useState(false);
  const [query,setQuery] = useState("");
  const [error,setError]=useState("");
  const [notice,setNotice]=useState("");
  const load=useCallback(async()=>{try{setRows(await api<Account[]>(`/api/financial-accounts/${includeInactive?"?include_inactive=1":""}`));}catch(e){setError(e instanceof Error?e.message:"تعذر تحميل الحسابات.");}},[includeInactive]);
  useEffect(()=>{void load();},[load]);
  const save=async()=>{
    setBusy(true);setError("");setNotice("");
    try{
      const created=await api<Account>("/api/financial-accounts/",{method:"POST",body:JSON.stringify({name,account_type:type,currency_code:"EGP",opening_balance:opening})});
      setNotice(`تم إنشاء الحساب ${created.code}.`);setName("");setOpening("0");await load();
    }catch(e){setError(e instanceof Error?e.message:"تعذر إنشاء الحساب.");}
    finally{setBusy(false);}
  };
  const toggle=async(row:Account)=>{
    setBusy(true);setError("");setNotice("");
    try{await api(`/api/financial-accounts/${row.id}/`,{method:"PATCH",body:JSON.stringify({is_active:!row.is_active})});setNotice(row.is_active?"تم إيقاف الحساب.":"تم تنشيط الحساب.");await load();}
    catch(e){setError(e instanceof Error?e.message:"تعذر تعديل الحساب.");}
    finally{setBusy(false);}
  };
  return <section className="panel">
    <div className="panel-head"><div><span className="eyebrow">CASH & BANK</span><h2>إدارة الخزائن والحسابات البنكية</h2><p>أرصدة فعلية ناتجة عن الرصيد الافتتاحي وسندات القبض والصرف والقيود العكسية.</p></div></div>
    {error&&<div className="alert">{error}</div>}{notice&&<div className="notice">{notice}</div>}
    <h3>إضافة حساب مالي</h3>
    <div className="form-grid">
      <label>اسم الحساب<input value={name} onChange={e=>setName(e.target.value)} placeholder="مثال: الخزينة الرئيسية"/></label>
      <label>نوع الحساب<select value={type} onChange={e=>setType(e.target.value as "cash"|"bank")}><option value="cash">خزينة نقدية</option><option value="bank">حساب بنكي</option></select></label>
      <label>الرصيد الافتتاحي (EGP)<input type="number" min="0" step="0.01" value={opening} onChange={e=>setOpening(e.target.value)}/></label>
    </div>
    <button className="primary" disabled={busy||!name.trim()||Number(opening)<0} onClick={()=>void save()}>{busy?"جارٍ الحفظ...":"إنشاء الحساب"}</button>
    <div className="panel-head"><div><h3>الحسابات المسجلة</h3><p>الأرصدة الحالية بالجنيه المصري.</p></div><label className="inline-check"><input type="checkbox" checked={includeInactive} onChange={e=>setIncludeInactive(e.target.checked)}/> إظهار الحسابات المتوقفة</label></div>
<input aria-label="بحث شامل" placeholder="بحث شامل..." value={query} onChange={e=>setQuery(e.target.value)}/>
    <div className="table-wrap"><table><thead><tr><th>الكود</th><th>اسم الحساب</th><th>النوع</th><th>العملة</th><th>الرصيد الحالي</th><th>الحالة</th><th>الإجراء</th></tr></thead><tbody>
      {rows.filter(row=>matchesSearch(row,query)).map(row=><tr key={row.id}><td>{row.code}</td><td>{row.name}</td><td>{row.account_type==="cash"?"خزينة":"بنك"}</td><td>{row.currency_code}</td><td><b>{money(row.balance)}</b></td><td>{row.is_active?"نشط":"متوقف"}</td><td><button className="secondary" disabled={busy} onClick={()=>void toggle(row)}>{row.is_active?"إيقاف":"تنشيط"}</button></td></tr>)}
      {!rows.length&&<tr><td colSpan={7} className="empty">لا توجد حسابات مالية مسجلة.</td></tr>}
    </tbody></table></div>
  </section>;
}
