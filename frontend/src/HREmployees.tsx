import { useCallback, useEffect, useState } from "react";

type Employee = {
  id: number; employee_no: string; full_name: string; national_id: string;
  phone: string; email: string; address: string; hire_date: string;
  employment_status: string; department_id: number | null; department_name: string;
  job_title_id: number | null; job_title_name: string; branch_id: number | null;
  contract_type: string; contract_start: string; contract_end: string;
  basic_salary: string; notes: string;
};
type Lookup = { id: number; code: string; name: string };
type Shift = Lookup & { start_time: string; end_time: string; ends_next_day: boolean; duration_minutes: number; grace_minutes: number };

async function localDate() { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; }

function request<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, { credentials: "same-origin", ...init, headers: {
    "Content-Type": "application/json", ...(init?.headers || {}),
  }});
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || data.detail || "تعذر تنفيذ الطلب.");
  return data as T;
}

export default function HREmployees() {
  const [rows, setRows] = useState<Employee[]>([]);
  const [departments, setDepartments] = useState<Lookup[]>([]);
  const [jobs, setJobs] = useState<Lookup[]>([]);
  const [shifts, setShifts] = useState<Shift[]>([]);
  const [departmentDraft, setDepartmentDraft] = useState({ code: "", name: "" });
  const [jobDraft, setJobDraft] = useState({ code: "", name: "" });
  const [shiftDraft, setShiftDraft] = useState({ code: "", name: "", start_time: "08:00", end_time: "16:00", ends_next_day: false, grace_minutes: "10" });
  const [lookupBusy, setLookupBusy] = useState(false);
  const [query, setQuery] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [editing, setEditing] = useState<number | null>(null);
  const blank = { full_name: "", national_id: "", phone: "", email: "", address: "",
    hire_date: localDate(), employment_status: "active",
    department_id: "", job_title_id: "", contract_type: "permanent",
    contract_start: "", contract_end: "", basic_salary: "0", notes: "" };
  const [form, setForm] = useState(blank);
  const load = useCallback(async () => {
    const [employees, depts, titles, shiftRows] = await Promise.all([
      request<Employee[]>("/api/hr/employees/"),
      request<Lookup[]>("/api/hr/lookups/departments/"),
      request<Lookup[]>("/api/hr/lookups/job-titles/"),
      request<Shift[]>("/api/hr/lookups/shifts/"),
    ]);
    setRows(employees); setDepartments(depts); setJobs(titles); setShifts(shiftRows);
  }, []);
  useEffect(() => { void load().catch(e => setError(e.message)); }, [load]);
  const change = (key: keyof typeof blank, value: string) => setForm(old => ({ ...old, [key]: value }));
  const saveLookup = async (kind: "departments" | "job-titles", draft: { code: string; name: string }, reset: () => void) => {
    setLookupBusy(true); setError("");
    try { await request(`/api/hr/lookups/${kind}/`, { method: "POST", body: JSON.stringify(draft) }); reset(); await load(); }
    catch (e) { setError(e instanceof Error ? e.message : "تعذر حفظ البيانات."); }
    finally { setLookupBusy(false); }
  };
  const saveShift = async (event: React.FormEvent) => {
    event.preventDefault(); setLookupBusy(true); setError("");
    try { await request("/api/hr/lookups/shifts/", { method: "POST", body: JSON.stringify({ ...shiftDraft, grace_minutes: Number(shiftDraft.grace_minutes) }) }); setShiftDraft({ code: "", name: "", start_time: "08:00", end_time: "16:00", ends_next_day: false, grace_minutes: "10" }); await load(); }
    catch (e) { setError(e instanceof Error ? e.message : "تعذر حفظ الوردية."); }
    finally { setLookupBusy(false); }
  };
  const startEdit = (row: Employee) => {
    setEditing(row.id);
    setForm({ full_name: row.full_name, national_id: row.national_id, phone: row.phone,
      email: row.email, address: row.address, hire_date: row.hire_date,
      employment_status: row.employment_status, department_id: row.department_id ? String(row.department_id) : "",
      job_title_id: row.job_title_id ? String(row.job_title_id) : "", contract_type: row.contract_type,
      contract_start: row.contract_start, contract_end: row.contract_end,
      basic_salary: row.basic_salary, notes: row.notes });
  };
  const save = async (event: React.FormEvent) => {
    event.preventDefault(); setBusy(true); setError("");
    try {
      const payload = { ...form, department_id: form.department_id || null,
        job_title_id: form.job_title_id || null, contract_start: form.contract_start || null,
        contract_end: form.contract_end || null };
      if (editing) await request<Employee>(`/api/hr/employees/${editing}/`, { method: "PATCH", body: JSON.stringify(payload) });
      else await request<Employee>("/api/hr/employees/", { method: "POST", body: JSON.stringify(payload) });
      setForm(blank); setEditing(null); await load();
    } catch (e) { setError(e instanceof Error ? e.message : "تعذر حفظ الموظف."); }
    finally { setBusy(false); }
  };
  const filtered = rows.filter(row => [row.employee_no, row.full_name, row.phone, row.national_id].some(v => v.toLowerCase().includes(query.toLowerCase())));
  return <section className="panel">
    <div className="panel-head"><div><span className="eyebrow">HUMAN RESOURCES</span><h2>ملفات الموظفين</h2><p>السجل الوظيفي الأساسي — الحضور والمرتبات والسلف والجزاءات ستُربط بملف الموظف.</p></div><button className="secondary" type="button" onClick={() => { setForm(blank); setEditing(null); }}>موظف جديد</button></div>
    {error && <div className="alert" role="alert">{error}</div>}
    <form onSubmit={save} className="form-grid">
      <label>اسم الموظف<input required value={form.full_name} onChange={e => change("full_name", e.target.value)}/></label>
      <label>الرقم القومي<input value={form.national_id} onChange={e => change("national_id", e.target.value)}/></label>
      <label>رقم الهاتف<input value={form.phone} onChange={e => change("phone", e.target.value)}/></label>
      <label>البريد الإلكتروني<input type="email" value={form.email} onChange={e => change("email", e.target.value)}/></label>
      <label>تاريخ التعيين<input required type="date" value={form.hire_date} onChange={e => change("hire_date", e.target.value)}/></label>
      <label>الإدارة<select value={form.department_id} onChange={e => change("department_id", e.target.value)}><option value="">غير محدد</option>{departments.map(x => <option key={x.id} value={x.id}>{x.name}</option>)}</select></label>
      <label>الوظيفة<select value={form.job_title_id} onChange={e => change("job_title_id", e.target.value)}><option value="">غير محدد</option>{jobs.map(x => <option key={x.id} value={x.id}>{x.name}</option>)}</select></label>
      <label>نوع العقد<select value={form.contract_type} onChange={e => change("contract_type", e.target.value)}><option value="permanent">دائم</option><option value="temporary">مؤقت</option><option value="daily">يومية</option><option value="other">أخرى</option></select></label>
      <label>بداية العقد<input type="date" value={form.contract_start} onChange={e => change("contract_start", e.target.value)}/></label>
      <label>نهاية العقد<input type="date" value={form.contract_end} onChange={e => change("contract_end", e.target.value)}/></label>
      <label>المرتب الأساسي (جنيه)<input type="number" min="0" step="0.01" value={form.basic_salary} onChange={e => change("basic_salary", e.target.value)}/></label>
      <label>الحالة الوظيفية<select value={form.employment_status} onChange={e => change("employment_status", e.target.value)}><option value="active">على رأس العمل</option><option value="on_leave">إجازة</option><option value="suspended">موقوف</option><option value="terminated">منتهي الخدمة</option></select></label>
      <label style={{gridColumn:"1 / -1"}}>العنوان<textarea value={form.address} onChange={e => change("address", e.target.value)}/></label>
      <label style={{gridColumn:"1 / -1"}}>ملاحظات<textarea value={form.notes} onChange={e => change("notes", e.target.value)}/></label>
      <div style={{gridColumn:"1 / -1",display:"flex",gap:8}}><button className="primary" disabled={busy}>{busy ? "جارٍ الحفظ..." : editing ? "حفظ التعديلات" : "إضافة الموظف"}</button>{editing && <button className="secondary" type="button" onClick={() => {setEditing(null);setForm(blank);}}>إلغاء</button>}</div>
    </form>
    <section style={{marginTop:28}}><div className="panel-head"><div><h3>إعدادات شؤون الموظفين</h3><p>إدارة الإدارات والوظائف وتعريف الورديات قبل تشغيل الحضور والانصراف.</p></div></div>
      <div className="form-grid">
        <form onSubmit={e => { e.preventDefault(); void saveLookup("departments", departmentDraft, () => setDepartmentDraft({code:"",name:""})); }}>
          <h4>إضافة إدارة</h4><label>كود الإدارة<input required value={departmentDraft.code} onChange={e=>setDepartmentDraft(v=>({...v,code:e.target.value}))}/></label><label>اسم الإدارة<input required value={departmentDraft.name} onChange={e=>setDepartmentDraft(v=>({...v,name:e.target.value}))}/></label><button className="secondary" disabled={lookupBusy}>حفظ الإدارة</button>
        </form>
        <form onSubmit={e => { e.preventDefault(); void saveLookup("job-titles", jobDraft, () => setJobDraft({code:"",name:""})); }}>
          <h4>إضافة وظيفة</h4><label>كود الوظيفة<input required value={jobDraft.code} onChange={e=>setJobDraft(v=>({...v,code:e.target.value}))}/></label><label>اسم الوظيفة<input required value={jobDraft.name} onChange={e=>setJobDraft(v=>({...v,name:e.target.value}))}/></label><button className="secondary" disabled={lookupBusy}>حفظ الوظيفة</button>
        </form>
        <form onSubmit={saveShift}>
          <h4>إضافة وردية</h4><label>كود الوردية<input required value={shiftDraft.code} onChange={e=>setShiftDraft(v=>({...v,code:e.target.value}))}/></label><label>اسم الوردية<input required value={shiftDraft.name} onChange={e=>setShiftDraft(v=>({...v,name:e.target.value}))}/></label><label>من<input required type="time" value={shiftDraft.start_time} onChange={e=>setShiftDraft(v=>({...v,start_time:e.target.value}))}/></label><label>إلى<input required type="time" value={shiftDraft.end_time} onChange={e=>setShiftDraft(v=>({...v,end_time:e.target.value}))}/></label><label><input type="checkbox" checked={shiftDraft.ends_next_day} onChange={e=>setShiftDraft(v=>({...v,ends_next_day:e.target.checked}))}/> الوردية تنتهي في اليوم التالي</label><label>السماح بالتأخير (دقيقة)<input type="number" min="0" max="360" value={shiftDraft.grace_minutes} onChange={e=>setShiftDraft(v=>({...v,grace_minutes:e.target.value}))}/></label><button className="secondary" disabled={lookupBusy}>حفظ الوردية</button>
        </form>
      </div>
      <div className="table-wrap"><table><thead><tr><th>الوردية</th><th>من</th><th>إلى</th><th>المدة</th><th>السماح</th></tr></thead><tbody>{shifts.map(s=><tr key={s.id}><td>{s.name} · {s.code}</td><td>{s.start_time}</td><td>{s.end_time}{s.ends_next_day ? " (اليوم التالي)" : ""}</td><td>{Math.floor(s.duration_minutes/60)} ساعة و{s.duration_minutes%60} دقيقة</td><td>{s.grace_minutes} دقيقة</td></tr>)}{!shifts.length && <tr><td colSpan={5} className="empty">لا توجد ورديات معرفة.</td></tr>}</tbody></table></div>
    </section>
    <div className="panel-head" style={{marginTop:24}}><h3>سجل الموظفين ({filtered.length})</h3><input placeholder="بحث بالاسم أو الكود أو الهاتف" value={query} onChange={e => setQuery(e.target.value)} /></div>
    <div className="table-wrap"><table><thead><tr><th>كود الموظف</th><th>الاسم</th><th>الإدارة / الوظيفة</th><th>تاريخ التعيين</th><th>الحالة</th><th>المرتب الأساسي</th><th>إجراء</th></tr></thead><tbody>
      {filtered.map(row => <tr key={row.id}><td>{row.employee_no}</td><td>{row.full_name}<small>{row.phone}</small></td><td>{row.department_name || "—"}<small>{row.job_title_name}</small></td><td>{row.hire_date}</td><td>{({active:"على رأس العمل",on_leave:"إجازة",suspended:"موقوف",terminated:"منتهي الخدمة"} as Record<string,string>)[row.employment_status] || row.employment_status}</td><td>{Number(row.basic_salary).toLocaleString("ar-EG",{style:"currency",currency:"EGP"})}</td><td><button className="secondary" type="button" onClick={() => startEdit(row)}>تعديل</button></td></tr>)}
      {!filtered.length && <tr><td colSpan={7} className="empty">لا توجد سجلات موظفين.</td></tr>}
    </tbody></table></div>
  </section>;
}
