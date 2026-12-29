import { useCallback, useEffect, useMemo, useRef, useState } from "react";

type Invoice = {
  id:number; invoice_no:string; invoice_type:"sales"|"purchase"; invoice_date:string;
  party_id:number; party_name:string; branch_id:number; warehouse_id:number; total_amount:string;
};
type Option = {id:number;code:string;name:string;branch_id?:number};
type Account = {id:number;code:string;name:string;account_type:"cash"|"bank";currency_code:string;balance:string;is_active:boolean};
type OpenInvoice = {invoice_id:number;invoice_no:string;outstanding:string};
type GoodsLine = {item_id:string;warehouse_id:string;quantity:string;unit_value:string};
type Exchange = {
  id:number;voucher_no:string;invoice_type:"sales"|"purchase";invoice_id:number;
  cash_amount:string;goods_amount:string;total_amount:string;status:string;
  goods_lines:Array<{id:number;item_id:number;item_code:string;item_name:string;warehouse_id:number;warehouse_name:string;quantity:string;unit_value:string;line_total:string}>;
};
type Props = {invoice:Invoice;items:Option[];onClose:()=>void;onChanged:()=>void};
function csrf(){return document.cookie.split("; ").find(x=>x.startsWith("csrftoken="))?.split("=")[1]||"";}
async function api<T>(url:string,options:RequestInit={}):Promise<T>{
  const headers=new Headers(options.headers||{});
  if(options.body)headers.set("Content-Type","application/json");
  if(options.method&&options.method!=="GET")headers.set("X-CSRFToken",csrf());
  const response=await fetch(url,{...options,headers,credentials:"same-origin"});
  const data=await response.json().catch(()=>({}));
  if(!response.ok)throw new Error(data.error||data.detail||"تعذر تنفيذ العملية.");
  return data as T;
}
const money=(value:string|number)=>new Intl.NumberFormat("ar-EG",{style:"currency",currency:"EGP"}).format(Number(value||0));
const today=()=>{const d=new Date();return `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,"0")}-${String(d.getDate()).padStart(2,"0")}`;};
const blankLine=(warehouseId:number|string="")=>({item_id:"",warehouse_id:String(warehouseId),quantity:"1",unit_value:""});

export default function InvoiceExchangePanel({invoice,items,onClose,onChanged}:Props){
  const [accounts,setAccounts]=useState<Account[]>([]);
  const [warehouses,setWarehouses]=useState<Option[]>([]);
  const [history,setHistory]=useState<Exchange[]>([]);
  const [outstanding,setOutstanding]=useState("0");
  const [cashAmount,setCashAmount]=useState("0");
  const [accountId,setAccountId]=useState("");
  const [paymentMethod,setPaymentMethod]=useState("cash");
  const [settlementDate,setSettlementDate]=useState(today());
  const [referenceNo,setReferenceNo]=useState("");
  const [notes,setNotes]=useState("");
  const [goodsLines,setGoodsLines]=useState<GoodsLine[]>([blankLine(invoice.warehouse_id)]);
  const [busy,setBusy]=useState(false);
  const pendingRequest=useRef<{fingerprint:string;key:string}|null>(null);
  const [error,setError]=useState("");
  const [notice,setNotice]=useState("");
  const partyType=invoice.invoice_type==="sales"?"customers":"suppliers";
  const load=useCallback(async()=>{
    const [open,exchanges,financial,stockrooms]=await Promise.all([
      api<OpenInvoice[]>(`/api/party-open-invoices/?type=${partyType}&party_id=${invoice.party_id}`),
      api<Exchange[]>(`/api/invoice-exchanges/?invoice_type=${invoice.invoice_type}&invoice_id=${invoice.id}`),
      api<Account[]>("/api/financial-accounts/"),
      api<Option[]>(`/api/master-data/warehouses/?branch_id=${invoice.branch_id}`)
    ]);
    setOutstanding(open.find(x=>x.invoice_id===invoice.id)?.outstanding||"0");
    setHistory(exchanges);setAccounts(financial.filter(x=>x.is_active&&x.currency_code==="EGP"));
    setWarehouses(stockrooms);
    setGoodsLines(current=>current.map((line,index)=>index===0&&!line.warehouse_id?{...line,warehouse_id:String(invoice.warehouse_id)}:line));
  },[invoice.id,invoice.invoice_type,invoice.party_id,invoice.branch_id,invoice.warehouse_id,partyType]);
  useEffect(()=>{void load().catch(e=>setError(e instanceof Error?e.message:"تعذر تحميل بيانات المقايضة."));},[load]);
  const goodsTotal=useMemo(()=>goodsLines.filter(line=>line.item_id).reduce((sum,line)=>sum+(Number(line.quantity)||0)*(Number(line.unit_value)||0),0),[goodsLines]);
  const cash=Number(cashAmount)||0;
  const eligibleAccounts=accounts.filter(account=>
    paymentMethod==="cash"?account.account_type==="cash":
    paymentMethod==="bank_transfer"||paymentMethod==="cheque"?account.account_type==="bank":true
  );
  const exchangeTotal=cash+goodsTotal;
  const updateLine=(index:number,patch:Partial<GoodsLine>)=>setGoodsLines(old=>old.map((line,i)=>i===index?{...line,...patch}:line));
  const submit=async()=>{
    setBusy(true);setError("");setNotice("");
    try{
      const lines=goodsLines.filter(line=>line.item_id&&line.warehouse_id&&line.quantity.trim()&&line.unit_value.trim());
      const payload={
        invoice_type:invoice.invoice_type,invoice_id:invoice.id,cash_amount:cashAmount||"0",
        financial_account_id:cash>0?Number(accountId):null,payment_method:paymentMethod,
        settlement_date:settlementDate,reference_no:referenceNo,notes,
        goods_lines:lines.map(line=>({item_id:Number(line.item_id),warehouse_id:Number(line.warehouse_id),quantity:line.quantity,unit_value:line.unit_value}))
      };
      const fingerprint=JSON.stringify(payload);
      if(pendingRequest.current?.fingerprint!==fingerprint){
        pendingRequest.current={fingerprint,key:typeof crypto!=="undefined"&&crypto.randomUUID?crypto.randomUUID():`exchange-${Date.now()}-${Math.random().toString(36).slice(2)}`};
      }
      const result=await api<Exchange>("/api/invoice-exchanges/",{method:"POST",body:JSON.stringify({...payload,idempotency_key:pendingRequest.current.key})});
      pendingRequest.current=null;
      setNotice(`تم تسجيل المقايضة ${result.voucher_no} بإجمالي ${money(result.total_amount)}.`);
      setCashAmount("0");setAccountId("");setReferenceNo("");setNotes("");setGoodsLines([blankLine(invoice.warehouse_id)]);
      await load();onChanged();
    }catch(e){setError(e instanceof Error?e.message:"تعذر تسجيل المقايضة.");}
    finally{setBusy(false);}
  };
  const reverse=async(row:Exchange)=>{
    if(!window.confirm(`تأكيد عكس مستند المقايضة ${row.voucher_no}؟ سيتم عكس المخزون والجزء النقدي إذا كان رصيد الحساب يسمح.`))return;
    setBusy(true);setError("");setNotice("");
    try{
      await api(`/api/invoice-exchanges/${row.id}/reverse/`,{method:"POST",body:JSON.stringify({})});
      setNotice(`تم عكس مستند المقايضة ${row.voucher_no}.`);await load();onChanged();
    }catch(e){setError(e instanceof Error?e.message:"تعذر عكس المقايضة.");}
    finally{setBusy(false);}
  };
  const goodsLinesValid=goodsLines.every(line=>!line.item_id
    ? !line.unit_value.trim()
    : !!line.warehouse_id&&Number(line.quantity)>0&&Number(line.unit_value)>0);
  const selectedItemIds=goodsLines.map(line=>line.item_id).filter(Boolean);
  const hasDuplicateItems=new Set(selectedItemIds).size!==selectedItemIds.length;
  const canSubmit=!busy&&cash>=0&&exchangeTotal>0&&exchangeTotal<=Number(outstanding)+0.00001&&
    (cash===0||!!accountId)&&goodsLinesValid&&!hasDuplicateItems;
  return <section className="panel">
    <div className="panel-head"><div><span className="eyebrow">GOODS & CASH EXCHANGE</span><h3>مقايضة الفاتورة {invoice.invoice_no}</h3><p>{invoice.invoice_type==="sales"?"استلام بضاعة من العميل مع تسوية نقدية اختيارية.":"تسليم بضاعة للمورد مع سداد نقدي اختياري."} · {invoice.party_name}</p></div><button className="secondary" onClick={onClose} disabled={busy}>إغلاق</button></div>
    {error&&<div className="alert">{error}</div>}{notice&&<div className="notice">{notice}</div>}
    <div className="quick-actions"><strong>المتبقي على الفاتورة: {money(outstanding)}</strong><strong>إجمالي المقايضة الحالية: {money(exchangeTotal)}</strong></div>
    {Number(outstanding)<=0?<p className="notice">الفاتورة مسددة بالكامل ولا يوجد مبلغ متبقٍ للمقايضة.</p>:<>
      <h4>الجزء النقدي</h4>
      <div className="form-grid">
        <label>المبلغ النقدي (EGP)<input type="number" min="0" step="0.01" value={cashAmount} onChange={e=>setCashAmount(e.target.value)}/></label>
        <label>الخزينة / البنك<select value={accountId} onChange={e=>setAccountId(e.target.value)} disabled={cash<=0}><option value="">— اختر الحساب عند وجود مبلغ نقدي —</option>{eligibleAccounts.map(a=><option key={a.id} value={a.id}>{a.code} · {a.name} · {money(a.balance)}</option>)}</select></label>
        <label>طريقة الدفع<select value={paymentMethod} onChange={e=>{setPaymentMethod(e.target.value);setAccountId("");}}><option value="cash">نقدي</option><option value="bank_transfer">تحويل بنكي</option><option value="cheque">شيك</option><option value="other">أخرى</option></select></label>
        <label>تاريخ التسوية<input type="date" value={settlementDate} onChange={e=>setSettlementDate(e.target.value)}/></label>
        <label>رقم المرجع<input value={referenceNo} onChange={e=>setReferenceNo(e.target.value)} placeholder="اختياري"/></label>
        <label>ملاحظات<input value={notes} onChange={e=>setNotes(e.target.value)} placeholder="اختياري"/></label>
      </div>
      <h4>البضاعة {invoice.invoice_type==="sales"?"المستلمة من العميل":"المسلّمة للمورد"}</h4>
      {goodsLines.map((line,index)=><div className="form-grid invoice-line" key={index}>
        <label>الصنف<select value={line.item_id} onChange={e=>updateLine(index,{item_id:e.target.value})}><option value="">— اختر الصنف —</option>{items.map(item=><option key={item.id} value={item.id}>{item.code} · {item.name}</option>)}</select></label>
        <label>المخزن<select value={line.warehouse_id} onChange={e=>updateLine(index,{warehouse_id:e.target.value})}><option value="">— اختر المخزن —</option>{warehouses.map(w=><option key={w.id} value={w.id}>{w.code} · {w.name}</option>)}</select></label>
        <label>الكمية<input type="number" min="0.001" step="0.001" value={line.quantity} onChange={e=>updateLine(index,{quantity:e.target.value})}/></label>
        <label>قيمة الوحدة (EGP)<input type="number" min="0.01" step="0.01" value={line.unit_value} onChange={e=>updateLine(index,{unit_value:e.target.value})}/></label>
        <button className="secondary" disabled={goodsLines.length===1||busy} onClick={()=>setGoodsLines(old=>old.filter((_,i)=>i!==index))}>حذف السطر</button>
      </div>)}
      <div className="quick-actions"><button className="secondary" disabled={busy} onClick={()=>setGoodsLines(old=>[...old,blankLine(invoice.warehouse_id)])}>إضافة صنف بضاعة</button><strong>قيمة البضاعة: {money(goodsTotal.toFixed(2))}</strong><button className="primary" disabled={!canSubmit} onClick={()=>void submit()}>{busy?"جارٍ التنفيذ...":"تسجيل المقايضة"}</button></div>
      {exchangeTotal>Number(outstanding)+0.00001&&<p className="alert">إجمالي المقايضة أكبر من المتبقي على الفاتورة.</p>}
      {hasDuplicateItems&&<p className="alert">لا يمكن تكرار الصنف في مستند المقايضة. عدّل الكمية في السطر الحالي.</p>}
    </>}
    <div className="panel-head"><div><h4>سجل المقايضات</h4><p>يظهر كل مستند وحالته، مع إمكانية العكس للمستند المرحّل.</p></div></div>
    <div className="table-wrap"><table><thead><tr><th>رقم المستند</th><th>نقدي</th><th>بضاعة</th><th>الإجمالي</th><th>الحالة</th><th>الإجراء</th></tr></thead><tbody>
      {history.map(row=><tr key={row.id}><td><b>{row.voucher_no}</b><div className="muted">{row.goods_lines.map(x=>`${x.item_name} × ${x.quantity}`).join("، ")}</div></td><td>{money(row.cash_amount)}</td><td>{money(row.goods_amount)}</td><td>{money(row.total_amount)}</td><td>{row.status==="posted"?"مرحّل":"معكوس"}</td><td>{row.status==="posted"?<button className="secondary" disabled={busy} onClick={()=>void reverse(row)}>عكس المقايضة</button>:"—"}</td></tr>)}
      {!history.length&&<tr><td colSpan={6} className="empty">لا توجد مقايضات مسجلة على هذه الفاتورة.</td></tr>}
    </tbody></table></div>
  </section>;
}
