import { useCallback, useEffect, useState } from "react";

type Employee = { id: number; employee_no: string; full_name: string };
type Advance = { id: number; employee_id: number; employee_no: string; employee_name: string; request_date: string; amount: string; reason: string; installments: number; status: string; repaid_amount: string };
type Penalty = { id: number; employee_id: number; employee_no: string; employee_name: string; penalty_date: string; penalty_type: string; reason: string; amount: string; status: string };
type Leave = { id: number; employee_id: number; employee_no: string; employee_name: string; leave_type: string; start_date: string; end_date: string; paid: boolean; reason: string; status: string };
type Period = { id: number; period_code: string; period_start: string; period_end: string; status: string; employee_count: number; total_net: string };
type PayrollEntry = { id: number; employee_no: string; employee_name: string; base_salary: string; allowances: string; bonuses: string; attendance_deduction: string; advance_deduction: string; penalty_deduction: string; other_deductions: string; net_salary: string; paid_amount: string; payment_status: string };
type Section = "payroll" | "advances" | "penalties" | "leaves";

function localDate() { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,"0")}-${String(d.getDate()).padStart(2,"0")}`; }
async function api<T>(url: string, init?: RequestInit): Promise<T> {
  const r = await fetch(url, { credentials: "same-origin", ...init, headers: { "Content-Type": "application/json", ...(init?.headers || {}) } });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.error || data.detail || "تعذر تنفيذ العملية.");
  return data as T;
}
const inputStyle = { width: "100%" };

export default function HROperations({ permissions, isSuperuser }: { permissions: string[]; isSuperuser: boolean }) {
  const hasPermission = (code: string) => isSuperuser || permissions.includes(`core.${code}`);
  const canAddPayroll = hasPermission("add_hrpayrollperiod");
  const canChangePayroll = hasPermission("change_hrpayrollperiod");
  const canChangePayrollEntry = hasPermission("change_hrpayrollentry");
  const canAddAdvance = hasPermission("add_hradvance");
  const canChangeAdvance = hasPermission("change_hradvance");
  const canAddPenalty = hasPermission("add_hrpenalty");
  const canChangePenalty = hasPermission("change_hrpenalty");
  const canAddLeave = hasPermission("add_hrleaverequest");
  const canChangeLeave = hasPermission("change_hrleaverequest");
  const [section, setSection] = useState<Section>("payroll");
  const [employees, setEmployees] = useState<Employee[]>([]);
  const [advances, setAdvances] = useState<Advance[]>([]);
  const [penalties, setPenalties] = useState<Penalty[]>([]);
  const [leaves, setLeaves] = useState<Leave[]>([]);
  const [periods, setPeriods] = useState<Period[]>([]);
  const [selectedPeriod, setSelectedPeriod] = useState<number | null>(null);
  const [payrollEntries, setPayrollEntries] = useState<PayrollEntry[]>([]);
  const [entryDrafts, setEntryDrafts] = useState<Record<number, Partial<PayrollEntry>>>({});
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [advanceForm, setAdvanceForm] = useState({ employee_id: "", request_date: localDate(), amount: "", installments: "1", reason: "" });
  const [advanceRepayDrafts, setAdvanceRepayDrafts] = useState<Record<number, string>>({});
  const [penaltyForm, setPenaltyForm] = useState({ employee_id: "", penalty_date: localDate(), penalty_type: "warning", amount: "0", reason: "" });
  const [leaveForm, setLeaveForm] = useState({ employee_id: "", leave_type: "annual", start_date: localDate(), end_date: localDate(), paid: true, reason: "" });
  const [periodForm, setPeriodForm] = useState({ period_code: "", period_start: localDate().slice(0,7)+"-01", period_end: localDate() });

  const load = useCallback(async () => {
    const [e,a,p,l,pr] = await Promise.all([
      api<Employee[]>("/api/hr/employees/"), api<Advance[]>("/api/hr/advances/"),
      api<Penalty[]>("/api/hr/penalties/"), api<Leave[]>("/api/hr/leaves/"),
      api<Period[]>("/api/hr/payroll/periods/"),
    ]);
    setEmployees(e); setAdvances(a); setPenalties(p); setLeaves(l); setPeriods(pr);
  }, []);
  useEffect(() => { void load().catch(e => setError(e.message)); }, [load]);

  const openPayrollPeriod = async (id: number) => {
    setBusy(true); setError("");
    try {
      const detail = await api<{entries: PayrollEntry[]}>(`/api/hr/payroll/periods/${id}/`);
      setSelectedPeriod(id); setPayrollEntries(detail.entries);
      setEntryDrafts(Object.fromEntries(detail.entries.map(entry => [entry.id, {...entry}])));
    } catch (e) { setError(e instanceof Error ? e.message : "تعذر تحميل تفاصيل المرتبات."); }
    finally { setBusy(false); }
  };
  const savePayrollEntry = async (entry: PayrollEntry) => {
    setBusy(true); setError("");
    try {
      await api(`/api/hr/payroll/entries/${entry.id}/`, {method:"PATCH", body:JSON.stringify(entryDrafts[entry.id] || {})});
      if (selectedPeriod !== null) await openPayrollPeriod(selectedPeriod);
      await load();
    } catch (e) { setError(e instanceof Error ? e.message : "تعذر حفظ بند المرتب."); }
    finally { setBusy(false); }
  };
  const submit = async (url: string, data: unknown, reset: () => void) => {
    setBusy(true); setError("");
    try { await api(url, { method: "POST", body: JSON.stringify(data) }); reset(); await load(); }
    catch (e) { setError(e instanceof Error ? e.message : "تعذر تنفيذ العملية."); }
    finally { setBusy(false); }
  };
  const action = async (url: string, actionName: string, extra: Record<string, unknown> = {}): Promise<boolean> => {
    setBusy(true); setError("");
    try { await api(url, { method: "POST", body: JSON.stringify({ action: actionName, ...extra }) }); await load(); return true; }
    catch (e) { setError(e instanceof Error ? e.message : "تعذر تنفيذ الإجراء."); return false; }
    finally { setBusy(false); }
  };
  const employeeSelect = (value: string, onChange: (v: string) => void) => <select required style={inputStyle} value={value} onChange={e=>onChange(e.target.value)}><option value="">اختر الموظف</option>{employees.map(e=><option key={e.id} value={e.id}>{e.employee_no} · {e.full_name}</option>)}</select>;
  const nav: [Section,string][] = [["payroll","المرتبات"],["advances","السلف"],["penalties","الجزاءات"],["leaves","الإجازات"]];
  return <section className="panel">
    <div className="panel-head"><div><span className="eyebrow">AHT TRADING · HR</span><h2>إدارة شؤون الموظفين</h2><p>المرتبات والسلف والجزاءات والإجازات مع مسارات اعتماد وتسجيل للحركات.</p></div><button className="secondary" type="button" disabled={busy} onClick={()=>void load()}>تحديث البيانات</button></div>
    {error && <div className="alert" role="alert">{error}</div>}
    <div className="tabs" style={{display:"flex",gap:8,flexWrap:"wrap",marginBottom:20}}>{nav.map(([key,label])=><button key={key} type="button" className={section===key?"primary":"secondary"} onClick={()=>setSection(key)}>{label}</button>)}</div>
    {section==="payroll" && <>
      {canAddPayroll && <><h3>إنشاء فترة مرتبات</h3>
      <form className="form-grid" onSubmit={e=>{e.preventDefault();void submit("/api/hr/payroll/periods/",periodForm,()=>setPeriodForm({period_code:"",period_start:localDate().slice(0,7)+"-01",period_end:localDate()}));}}>
        <label>كود الفترة<input required value={periodForm.period_code} onChange={e=>setPeriodForm(v=>({...v,period_code:e.target.value}))}/></label>
        <label>من تاريخ<input required type="date" value={periodForm.period_start} onChange={e=>setPeriodForm(v=>({...v,period_start:e.target.value}))}/></label>
        <label>إلى تاريخ<input required type="date" value={periodForm.period_end} onChange={e=>setPeriodForm(v=>({...v,period_end:e.target.value}))}/></label>
        <button className="primary" disabled={busy}>إنشاء وحساب المرتبات الأساسية</button>
      </form></>}
      <div className="table-wrap"><table><thead><tr><th>الفترة</th><th>من</th><th>إلى</th><th>الموظفون</th><th>صافي المرتبات</th><th>الحالة</th><th>التفاصيل / الاعتماد</th></tr></thead><tbody>{periods.map(p=><tr key={p.id}><td>{p.period_code}</td><td>{p.period_start}</td><td>{p.period_end}</td><td>{p.employee_count}</td><td>{p.total_net}</td><td>{p.status}</td><td><button type="button" className="secondary" disabled={busy} onClick={()=>void openPayrollPeriod(p.id)}>تفاصيل البنود</button> {canChangePayroll && (p.status==="draft"? <button type="button" className="secondary" disabled={busy} onClick={()=>void action(`/api/hr/payroll/periods/${p.id}/`,"approve")}>اعتماد</button>:p.status==="approved"?<button type="button" className="secondary" disabled={busy} onClick={()=>void action(`/api/hr/payroll/periods/${p.id}/`,"post")}>ترحيل</button>:"—")}</td></tr>)}</tbody></table></div>
      {selectedPeriod !== null && <><h3>تفاصيل بنود المرتبات</h3><div className="table-wrap"><table><thead><tr><th>الموظف</th><th>أساسي</th><th>بدلات</th><th>مكافآت</th><th>خصم حضور</th><th>خصم سلفة</th><th>خصم جزاء</th><th>خصومات أخرى</th><th>الصافي</th><th>مدفوع</th><th>حفظ</th></tr></thead><tbody>{payrollEntries.map(entry=>{const draft=entryDrafts[entry.id]||entry;const field=(key:keyof PayrollEntry)=> <input aria-label={key} type="number" min="0" step="0.01" disabled={(periods.find(p=>p.id===selectedPeriod)?.status!=="draft" && key!=="paid_amount") || (periods.find(p=>p.id===selectedPeriod)?.status!=="posted" && key==="paid_amount")} value={String(draft[key]??"0")} onChange={e=>setEntryDrafts(v=>({...v,[entry.id]:{...draft,[key]:e.target.value}}))}/>;return <tr key={entry.id}><td>{entry.employee_no} · {entry.employee_name}</td><td>{entry.base_salary}</td><td>{field("allowances")}</td><td>{field("bonuses")}</td><td>{field("attendance_deduction")}</td><td>{field("advance_deduction")}</td><td>{field("penalty_deduction")}</td><td>{field("other_deductions")}</td><td>{entry.net_salary}</td><td>{periods.find(p=>p.id===selectedPeriod)?.status==="posted"?field("paid_amount"):entry.paid_amount}</td><td>{canChangePayrollEntry && <button type="button" disabled={busy} onClick={()=>void savePayrollEntry(entry)}>حفظ</button>}</td></tr>})}</tbody></table></div><button type="button" className="secondary" onClick={()=>{setSelectedPeriod(null);setPayrollEntries([]);}}>إغلاق التفاصيل</button></>}
      <p className="muted">يمكن تعديل البدلات والخصومات أثناء المسودة، وتسجيل المدفوع بعد ترحيل الفترة. التسجيل هنا لا ينشئ قيدًا محاسبيًا أو حركة خزينة؛ الربط المحاسبي ما زال منفصلًا وغير مكتمل.</p>
    </>}
    {section==="advances" && <>
      {canAddAdvance && <><h3>تسجيل سلفة</h3><form className="form-grid" onSubmit={e=>{e.preventDefault();void submit("/api/hr/advances/",advanceForm,()=>setAdvanceForm({employee_id:"",request_date:localDate(),amount:"",installments:"1",reason:""}));}}>
        <label>الموظف{employeeSelect(advanceForm.employee_id,v=>setAdvanceForm(x=>({...x,employee_id:v})))}</label>
        <label>تاريخ الطلب<input required type="date" value={advanceForm.request_date} onChange={e=>setAdvanceForm(v=>({...v,request_date:e.target.value}))}/></label>
        <label>المبلغ<input required type="number" min="0.01" step="0.01" value={advanceForm.amount} onChange={e=>setAdvanceForm(v=>({...v,amount:e.target.value}))}/></label>
        <label>عدد الأقساط<input required type="number" min="1" max="36" value={advanceForm.installments} onChange={e=>setAdvanceForm(v=>({...v,installments:e.target.value}))}/></label>
        <label style={{gridColumn:"1/-1"}}>السبب<input required value={advanceForm.reason} onChange={e=>setAdvanceForm(v=>({...v,reason:e.target.value}))}/></label>
        <button className="primary" disabled={busy}>حفظ طلب السلفة</button>
      </form></>}
      <div className="table-wrap"><table><thead><tr><th>الموظف</th><th>التاريخ</th><th>المبلغ</th><th>الأقساط</th><th>المسدد</th><th>الحالة</th><th>إجراء</th></tr></thead><tbody>{advances.map(a=><tr key={a.id}><td>{a.employee_name}</td><td>{a.request_date}</td><td>{a.amount}</td><td>{a.installments}</td><td>{a.repaid_amount}</td><td>{a.status}</td><td>{canChangeAdvance && (a.status==="requested"? <><button disabled={busy} onClick={()=>void action(`/api/hr/advances/${a.id}/action/`,"approve")}>اعتماد</button> <button className="secondary" disabled={busy} onClick={()=>void action(`/api/hr/advances/${a.id}/action/`,"reject")}>رفض</button></>:a.status==="approved"?<button disabled={busy} onClick={()=>void action(`/api/hr/advances/${a.id}/action/`,"pay")}>تأكيد الصرف</button>:a.status==="paid"?<div style={{display:"flex",gap:6,alignItems:"center"}}><input aria-label="مبلغ السداد" type="number" min="0.01" step="0.01" style={{width:100}} placeholder="مبلغ السداد" value={advanceRepayDrafts[a.id]||""} onChange={e=>setAdvanceRepayDrafts(v=>({...v,[a.id]:e.target.value}))}/><button disabled={busy||!advanceRepayDrafts[a.id]} onClick={()=>void action(`/api/hr/advances/${a.id}/action/`,"repay",{amount:advanceRepayDrafts[a.id]}).then(ok=>{if(ok)setAdvanceRepayDrafts(v=>({...v,[a.id]:""}));})}>تسجيل سداد</button></div>:"—")}</td></tr>)}</tbody></table></div>
    </>}
    {section==="penalties" && <>
      {canAddPenalty && <><h3>تسجيل جزاء</h3><form className="form-grid" onSubmit={e=>{e.preventDefault();void submit("/api/hr/penalties/",penaltyForm,()=>setPenaltyForm({employee_id:"",penalty_date:localDate(),penalty_type:"warning",amount:"0",reason:""}));}}>
        <label>الموظف{employeeSelect(penaltyForm.employee_id,v=>setPenaltyForm(x=>({...x,employee_id:v})))}</label>
        <label>تاريخ الجزاء<input required type="date" value={penaltyForm.penalty_date} onChange={e=>setPenaltyForm(v=>({...v,penalty_date:e.target.value}))}/></label>
        <label>نوع الجزاء<select value={penaltyForm.penalty_type} onChange={e=>setPenaltyForm(v=>({...v,penalty_type:e.target.value}))}><option value="warning">إنذار</option><option value="deduction">خصم مالي</option><option value="suspension">إيقاف</option><option value="other">أخرى</option></select></label>
        <label>قيمة الخصم<input type="number" min="0" step="0.01" value={penaltyForm.amount} onChange={e=>setPenaltyForm(v=>({...v,amount:e.target.value}))}/></label>
        <label style={{gridColumn:"1/-1"}}>السبب<input required value={penaltyForm.reason} onChange={e=>setPenaltyForm(v=>({...v,reason:e.target.value}))}/></label>
        <button className="primary" disabled={busy}>حفظ الجزاء</button>
      </form></>}
      {selectedPeriod !== null && <p className="muted">فترة المرتبات المحددة لترحيل الخصومات: {periods.find(x=>x.id===selectedPeriod)?.period_code || selectedPeriod}</p>}
      {selectedPeriod === null && <p className="muted">لترحيل خصم معتمد، افتح أولًا فترة مرتبات مسودة من قسم المرتبات.</p>}
      <div className="table-wrap"><table><thead><tr><th>الموظف</th><th>التاريخ</th><th>النوع</th><th>الخصم</th><th>السبب</th><th>الحالة</th><th>الإجراء</th></tr></thead><tbody>{penalties.map(p=><tr key={p.id}><td>{p.employee_name}</td><td>{p.penalty_date}</td><td>{p.penalty_type}</td><td>{p.amount}</td><td>{p.reason}</td><td>{p.status}</td><td>{canChangePenalty && <>{p.status==="pending"?<><button disabled={busy} onClick={()=>void action(`/api/hr/penalties/${p.id}/action/`,"approve")}>اعتماد</button> <button className="secondary" disabled={busy} onClick={()=>void action(`/api/hr/penalties/${p.id}/action/`,"reject")}>رفض</button></>:p.status==="approved" && p.penalty_type==="deduction" && Number(p.amount)>0 && selectedPeriod!==null && periods.find(x=>x.id===selectedPeriod)?.status==="draft"?<button disabled={busy} onClick={()=>void (async()=>{if(await action(`/api/hr/penalties/${p.id}/action/`,"apply",{period_id:selectedPeriod})){await openPayrollPeriod(selectedPeriod);}})()}>ترحيل إلى المرتب</button>:"—"}</>}</td></tr>)}</tbody></table></div>
    </>}
    {section==="leaves" && <>
      {canAddLeave && <><h3>طلب إجازة</h3><form className="form-grid" onSubmit={e=>{e.preventDefault();void submit("/api/hr/leaves/",leaveForm,()=>setLeaveForm({employee_id:"",leave_type:"annual",start_date:localDate(),end_date:localDate(),paid:true,reason:""}));}}>
        <label>الموظف{employeeSelect(leaveForm.employee_id,v=>setLeaveForm(x=>({...x,employee_id:v})))}</label>
        <label>نوع الإجازة<select value={leaveForm.leave_type} onChange={e=>setLeaveForm(v=>({...v,leave_type:e.target.value,paid:e.target.value==="unpaid"?false:v.paid}))}><option value="annual">سنوية</option><option value="sick">مرضية</option><option value="unpaid">بدون أجر</option><option value="emergency">عارضة</option><option value="other">أخرى</option></select></label>
        <label>من<input required type="date" value={leaveForm.start_date} onChange={e=>setLeaveForm(v=>({...v,start_date:e.target.value}))}/></label>
        <label>إلى<input required type="date" value={leaveForm.end_date} onChange={e=>setLeaveForm(v=>({...v,end_date:e.target.value}))}/></label>
        <label><input type="checkbox" disabled={leaveForm.leave_type==="unpaid"} checked={leaveForm.paid} onChange={e=>setLeaveForm(v=>({...v,paid:e.target.checked}))}/> إجازة مدفوعة</label>
        <label style={{gridColumn:"1/-1"}}>السبب<input value={leaveForm.reason} onChange={e=>setLeaveForm(v=>({...v,reason:e.target.value}))}/></label>
        <button className="primary" disabled={busy}>حفظ طلب الإجازة</button>
      </form></>}
      <div className="table-wrap"><table><thead><tr><th>الموظف</th><th>النوع</th><th>من</th><th>إلى</th><th>الأجر</th><th>الحالة</th><th>إجراء</th></tr></thead><tbody>{leaves.map(l=><tr key={l.id}><td>{l.employee_name}</td><td>{l.leave_type}</td><td>{l.start_date}</td><td>{l.end_date}</td><td>{l.paid?"مدفوعة":"بدون أجر"}</td><td>{l.status}</td><td>{canChangeLeave && (l.status==="requested"?<><button disabled={busy} onClick={()=>void action(`/api/hr/leaves/${l.id}/action/`,"approve")}>اعتماد</button> <button className="secondary" disabled={busy} onClick={()=>void action(`/api/hr/leaves/${l.id}/action/`,"reject")}>رفض</button> <button className="secondary" disabled={busy} onClick={()=>void action(`/api/hr/leaves/${l.id}/action/`,"cancel")}>إلغاء الطلب</button></>:l.status==="approved"?<button className="secondary" disabled={busy} onClick={()=>void action(`/api/hr/leaves/${l.id}/action/`,"cancel")}>إلغاء الإجازة</button>:"—")}</td></tr>)}</tbody></table></div>
    </>}
  </section>;
}
