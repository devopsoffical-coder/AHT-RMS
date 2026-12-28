import {useEffect,useState} from "react";

type Invoice={id:number;invoice_no:string;invoice_type:"sales"|"purchase"};
type Line={line_id:number;item_name:string;new_quantity:string;new_unit_price:string};
type HistoryLine={line_id:number;item_name:string;old_quantity:string;new_quantity:string;old_unit_price:string;new_unit_price:string};
type History={id:number;reason:string;old_total:string;new_total:string;created_at:string;lines:HistoryLine[]};
type Preview={history?:History[];history_limit?:number;correction_version:number|null;lines:Line[];new_total:string;total_delta:string;inventory_feasible:boolean;posting_supported:boolean;has_changes:boolean;posting_blocking_reasons:string[];blocking_reasons:string[]};
const newKey=()=>globalThis.crypto?.randomUUID?.()??`correction-${Date.now()}-${Math.random().toString(36).slice(2)}`;
const money=(v:string)=>new Intl.NumberFormat("ar-EG",{style:"currency",currency:"EGP"}).format(Number(v));
function csrf(){return document.cookie.split("; ").find(x=>x.startsWith("csrftoken="))?.split("=")[1]||"";}
async function request<T>(url:string,method:string,body:unknown):Promise<T>{
  const response=await fetch(url,{method,credentials:"same-origin",headers:{"Content-Type":"application/json","X-CSRFToken":csrf()},body:JSON.stringify(body)});
  const data=await response.json().catch(()=>({}));
  if(!response.ok)throw new Error(data.detail||data.message||data.error||JSON.stringify(data));
  return data as T;
}
export default function InvoiceCorrectionPanel({invoice,onClose,onChanged}:{invoice:Invoice;onClose:()=>void;onChanged:()=>void}){
  const [lines,setLines]=useState<Line[]>([]);
  const [reason,setReason]=useState("");
  const [history,setHistory]=useState<History[]>([]);
  const [preview,setPreview]=useState<Preview|null>(null);
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState("");
  const [key,setKey]=useState("");
  const base=`/api/invoice-management/${invoice.invoice_type}/${invoice.id}`;
  const payload=()=>({reason,lines:lines.map(l=>({line_id:l.line_id,quantity:l.new_quantity,[invoice.invoice_type==="sales"?"unit_price":"unit_cost"]:l.new_unit_price}))});
  const load=async(signal:AbortSignal)=>{
    const response=await fetch(base+"/correction-preview/",{credentials:"same-origin",signal});
    if(!response.ok)throw new Error(await response.text());
    const data=await response.json() as Preview;
    setLines(data.lines);setHistory(data.history??[]);
  };
  useEffect(()=>{const controller=new AbortController();setLines([]);setHistory([]);setPreview(null);setKey("");setError("");void load(controller.signal).catch(e=>{if(!controller.signal.aborted)setError(e instanceof Error?e.message:String(e));});return()=>controller.abort();},[base]);
  const change=(id:number,patch:Partial<Line>)=>{setLines(old=>old.map(l=>l.line_id===id?{...l,...patch}:l));setPreview(null);setKey("");};
  const inspect=async()=>{setBusy(true);setError("");try{const data=await request<Preview>(base+"/correction-preview/","POST",payload());setPreview(data);setKey(newKey());}catch(e){setError(e instanceof Error?e.message:String(e));}finally{setBusy(false);}};
  const post=async()=>{if(!preview||!key||!window.confirm("اعتماد التصحيح وتحديث المخزون وحساب الطرف؟"))return;setBusy(true);setError("");try{await request(base+"/correction-post/","POST",{...payload(),expected_version:preview.correction_version,idempotency_key:key});onChanged();onClose();}catch(e){setError(String(e));}finally{setBusy(false);}};
  return <section className="panel"><div className="panel-head"><h3>تصحيح فاتورة {invoice.invoice_no}</h3><button className="secondary" disabled={busy} onClick={onClose}>إغلاق</button></div>
  {lines.map(l=><div className="form-grid" key={l.line_id}><strong>{l.item_name}</strong><label>الكمية<input type="number" disabled={busy} min="0.001" step="0.001" value={l.new_quantity} onChange={e=>change(l.line_id,{new_quantity:e.target.value})}/></label><label>{invoice.invoice_type==="sales"?"سعر البيع":"تكلفة الشراء"}<input type="number" disabled={busy} min="0" step="0.01" value={l.new_unit_price} onChange={e=>change(l.line_id,{new_unit_price:e.target.value})}/></label></div>)}
  <label>سبب التصحيح<textarea disabled={busy} value={reason} onChange={e=>{setReason(e.target.value);setPreview(null);setKey("");}}/></label>
  {error&&<p role="alert">{error}</p>}
  <button className="secondary" disabled={busy||!lines.length||reason.trim().length<5} onClick={()=>void inspect()}>معاينة التصحيح</button>
  {preview&&<div><p>الإجمالي الجديد: {money(preview.new_total)} — الفرق: {money(preview.total_delta)}</p>{[...preview.blocking_reasons,...preview.posting_blocking_reasons].map((x,i)=><p key={i}>{x}</p>)}<button className="primary" disabled={busy||!preview.has_changes||!preview.inventory_feasible||!preview.posting_supported} onClick={()=>void post()}>اعتماد التصحيح</button></div>}
  {history.length>0&&<details><summary>سجل تصحيحات الفاتورة ({history.length})</summary>
  {history.map(h=><article key={h.id}><p><strong>تصحيح #{h.id}</strong> — {new Date(h.created_at).toLocaleString("ar-EG")}</p>
  <p>{h.reason}</p><p>{money(h.old_total)} ← {money(h.new_total)}</p>
  {h.lines.map(l=><p key={l.line_id}>{l.item_name}: الكمية {l.old_quantity} ← {l.new_quantity}، السعر/التكلفة {l.old_unit_price} ← {l.new_unit_price}</p>)}</article>)}
  {history.length===50&&<small>يظهر آخر 50 تصحيحًا.</small>}</details>}
  </section>;
}
