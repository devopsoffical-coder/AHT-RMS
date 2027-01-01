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
type LookupEdit = { kind: "departments" | "job-titles" | "shifts"; id: number; code: string; name: string; start_time?: string; end_time?: string; ends_next_day?: boolean; grace_minutes?: string };
type Shift = Lookup & { start_time: string; end_time: string; ends_next_day: boolean; duration_minutes: number; grace_minutes: number };
type Attendance = { id: number; employee_id: number; employee_no: string; employee_name: string; shift_id: number; shift_name: string; work_date: string; check_in_at: string | null; check_out_at: string | null; attendance_status: string; source: string; notes: string };

function localDate() { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; }
function localDateTimeInput(value: string) { const d = new Date(value); const pad = (n: number) => String(n).padStart(2, "0"); return `${d.getFullYear()}-${pad(d.getMonth()+1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`; }

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, { credentials: "same-origin", ...init, headers: {
    "Content-Type": "application/json", ...(init?.headers || {}),
  }});
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || data.detail || "تعذر تنفيذ الطلب.");
  return data as T;
}

export default function HREmployees({ permissions, isSuperuser }: { permissions: string[]; isSuperuser: boolean }) {
  const hasPermission = (code: string) => isSuperuser || permissions.includes(`core.${code}`);
  const canAddEmployee = hasPermission("add_hremployee");
  const canChangeEmployee = hasPermission("change_hremployee");
  const canAddDepartment = hasPermission("add_hrdepartment");
  const canAddJobTitle = hasPermission("add_hrjobtitle");
  const canAddShift = hasPermission("add_hrworkshift");
  const canChangeDepartment = hasPermission("change_hrdepartment");
  const canChangeJobTitle = hasPermission("change_hrjobtitle");
  const canChangeShift = hasPermission("change_hrworkshift");
  const canAddAttendance = hasPermission("add_hrattendancerecord");
  const canChangeAttendance = hasPermission("change_hrattendancerecord");
  const [rows, setRows] = useState<Employee[]>([]);
  const [departments, setDepartments] = useState<Lookup[]>([]);
  const [jobs, setJobs] = useState<Lookup[]>([]);
  const [shifts, setShifts] = useState<Shift[]>([]);
  const [departmentDraft, setDepartmentDraft] = useState({ code: "", name: "" });
  const [jobDraft, setJobDraft] = useState({ code: "", name: "" });
  const [shiftDraft, setShiftDraft] = useState({ code: "", name: "", start_time: "08:00", end_time: "16:00", ends_next_day: false, grace_minutes: "10" });
  const [lookupBusy, setLookupBusy] = useState(false);
  const [lookupEdit, setLookupEdit] = useState<LookupEdit | null>(null);
  const [lookupReason, setLookupReason] = useState("");
  const [correctionId, setCorrectionId] = useState<number | null>(null);
  const [correctionDraft, setCorrectionDraft] = useState({ check_in_at: "", check_out_at: "", reason: "" });
  const [attendanceRows, setAttendanceRows] = useState<Attendance[]>([]);
  const [attendanceDate, setAttendanceDate] = useState(localDate());
  const [attendanceEmployeeId, setAttendanceEmployeeId] = useState("");
  const [attendanceShiftId, setAttendanceShiftId] = useState("");
  const [attendanceBusy, setAttendanceBusy] = useState(false);
  const [absenceReason, setAbsenceReason] = useState("");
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
  const loadAttendance = async () => { const rows = await request<Attendance[]>(`/api/hr/attendance/?work_date=${encodeURIComponent(attendanceDate)}`); setAttendanceRows(rows); };
  const attendanceAction = async (action: "check_in" | "check_out", row?: Attendance) => {
    const employeeId = row ? String(row.employee_id) : attendanceEmployeeId;
    const shiftId = row ? String(row.shift_id) : attendanceShiftId;
    if (!employeeId || !shiftId) { setError("اختر الموظف والوردية أولًا."); return; }
    setAttendanceBusy(true); setError("");
    try { await request("/api/hr/attendance/", { method: "POST", body: JSON.stringify({ action, employee_id: Number(employeeId), shift_id: Number(shiftId), work_date: attendanceDate }) }); await loadAttendance(); }
    catch (e) { setError(e instanceof Error ? e.message : "تعذر تسجيل حركة الحضور."); }
    finally { setAttendanceBusy(false); }
  };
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
  const beginLookupEdit = (kind: LookupEdit["kind"], row: Lookup | Shift) => {
    setLookupEdit({ kind, id: row.id, code: row.code, name: row.name,
      ...(kind === "shifts" ? { start_time: (row as Shift).start_time, end_time: (row as Shift).end_time,
        ends_next_day: (row as Shift).ends_next_day, grace_minutes: String((row as Shift).grace_minutes) } : {}) });
    setLookupReason("");
  };
  const saveLookupEdit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!lookupEdit) return;
    setLookupBusy(true); setError("");
    try {
      const payload = { ...lookupEdit, grace_minutes: lookupEdit.grace_minutes === undefined ? undefined : Number(lookupEdit.grace_minutes), reason: lookupReason };
      await request(`/api/hr/lookups/${lookupEdit.kind}/`, { method: "PATCH", body: JSON.stringify(payload) });
      setLookupEdit(null); setLookupReason(""); await load();
    } catch (e) { setError(e instanceof Error ? e.message : "تعذر تعديل البيانات."); }
    finally { setLookupBusy(false); }
  };
  const deactivateLookup = async (kind: LookupEdit["kind"], row: Lookup | Shift) => {
    if (!window.confirm(`تأكيد تعطيل «${row.name}»؟ لن يتم حذف السجلات المرتبطة.`)) return;
    setLookupBusy(true); setError("");
    try {
      await request(`/api/hr/lookups/${kind}/`, { method: "PATCH", body: JSON.stringify({ id: row.id, is_active: false, reason: "تعطيل من شاشة إعدادات الموارد البشرية" }) });
      if (lookupEdit?.id === row.id) setLookupEdit(null);
      await load();
    } catch (e) { setError(e instanceof Error ? e.message : "تعذر تعطيل السجل."); }
    finally { setLookupBusy(false); }
  };
  const markAbsent = async () => {
    if (!attendanceEmployeeId || !attendanceShiftId || !absenceReason.trim()) {
      setError("اختر الموظف والوردية واكتب سبب تسجيل الغياب.");
      return;
    }
    setAttendanceBusy(true); setError("");
    try {
      await request("/api/hr/attendance/", { method: "POST", body: JSON.stringify({
        action: "mark_absent", employee_id: Number(attendanceEmployeeId),
        shift_id: Number(attendanceShiftId), work_date: attendanceDate, reason: absenceReason.trim(),
      }) });
      setAbsenceReason(""); await loadAttendance();
    } catch (e) { setError(e instanceof Error ? e.message : "تعذر تسجيل الغياب."); }
    finally { setAttendanceBusy(false); }
  };
  const beginAttendanceCorrection = (row: Attendance) => {
    setCorrectionId(row.id);
    setCorrectionDraft({
      check_in_at: row.check_in_at ? localDateTimeInput(row.check_in_at) : "",
      check_out_at: row.check_out_at ? localDateTimeInput(row.check_out_at) : "",
      reason: "",
    });
  };
  const saveAttendanceCorrection = async (row: Attendance) => {
    setAttendanceBusy(true); setError("");
    try {
      await request("/api/hr/attendance/", { method: "POST", body: JSON.stringify({
        action: "correct", attendance_id: row.id,
        check_in_at: correctionDraft.check_in_at || null,
        check_out_at: correctionDraft.check_out_at || null,
        reason: correctionDraft.reason,
      }) });
      setCorrectionId(null); await loadAttendance();
    } catch (e) { setError(e instanceof Error ? e.message : "تعذر تصحيح سجل الحضور."); }
    finally { setAttendanceBusy(false); }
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
    <div className="panel-head"><div><span className="eyebrow">HUMAN RESOURCES</span><h2>ملفات الموظفين</h2><p>السجل الوظيفي الأساسي — الحضور والمرتبات والسلف والجزاءات ستُربط بملف الموظف.</p></div>{canAddEmployee && <button className="secondary" type="button" onClick={() => { setForm(blank); setEditing(null); }}>موظف جديد</button>}</div>
    {error && <div className="alert" role="alert">{error}</div>}
    {(canAddEmployee || canChangeEmployee) && <form onSubmit={save} className="form-grid">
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
    </form>}
    <section style={{marginTop:28}}><div className="panel-head"><div><h3>إعدادات شؤون الموظفين</h3><p>إدارة الإدارات والوظائف وتعريف الورديات قبل تشغيل الحضور والانصراف.</p></div></div>
      <div className="form-grid">
        {canAddDepartment && <form onSubmit={e => { e.preventDefault(); void saveLookup("departments", departmentDraft, () => setDepartmentDraft({code:"",name:""})); }}>
          <h4>إضافة إدارة</h4><label>كود الإدارة<input required value={departmentDraft.code} onChange={e=>setDepartmentDraft(v=>({...v,code:e.target.value}))}/></label><label>اسم الإدارة<input required value={departmentDraft.name} onChange={e=>setDepartmentDraft(v=>({...v,name:e.target.value}))}/></label><button className="secondary" disabled={lookupBusy}>حفظ الإدارة</button>
        </form>}
        {canAddJobTitle && <form onSubmit={e => { e.preventDefault(); void saveLookup("job-titles", jobDraft, () => setJobDraft({code:"",name:""})); }}>
          <h4>إضافة وظيفة</h4><label>كود الوظيفة<input required value={jobDraft.code} onChange={e=>setJobDraft(v=>({...v,code:e.target.value}))}/></label><label>اسم الوظيفة<input required value={jobDraft.name} onChange={e=>setJobDraft(v=>({...v,name:e.target.value}))}/></label><button className="secondary" disabled={lookupBusy}>حفظ الوظيفة</button>
        </form>}
        {canAddShift && <form onSubmit={saveShift}>
          <h4>إضافة وردية</h4><label>كود الوردية<input required value={shiftDraft.code} onChange={e=>setShiftDraft(v=>({...v,code:e.target.value}))}/></label><label>اسم الوردية<input required value={shiftDraft.name} onChange={e=>setShiftDraft(v=>({...v,name:e.target.value}))}/></label><label>من<input required type="time" value={shiftDraft.start_time} onChange={e=>setShiftDraft(v=>({...v,start_time:e.target.value}))}/></label><label>إلى<input required type="time" value={shiftDraft.end_time} onChange={e=>setShiftDraft(v=>({...v,end_time:e.target.value}))}/></label><label><input type="checkbox" checked={shiftDraft.ends_next_day} onChange={e=>setShiftDraft(v=>({...v,ends_next_day:e.target.checked}))}/> الوردية تنتهي في اليوم التالي</label><label>السماح بالتأخير (دقيقة)<input type="number" min="0" max="360" value={shiftDraft.grace_minutes} onChange={e=>setShiftDraft(v=>({...v,grace_minutes:e.target.value}))}/></label><button className="secondary" disabled={lookupBusy}>حفظ الوردية</button>
        </form>}
      </div>
      {(canChangeDepartment || canChangeJobTitle) && <div className="form-grid">
        {canChangeDepartment && <div><h4>الإدارات</h4><div className="table-wrap"><table><thead><tr><th>الكود</th><th>الاسم</th><th>إجراء</th></tr></thead><tbody>{departments.map(row=><tr key={row.id}><td>{row.code}</td><td>{row.name}</td><td><button type="button" className="secondary" onClick={()=>beginLookupEdit("departments",row)}>تعديل</button> <button type="button" className="secondary" disabled={lookupBusy} onClick={()=>void deactivateLookup("departments",row)}>تعطيل</button></td></tr>)}</tbody></table></div></div>}
        {canChangeJobTitle && <div><h4>الوظائف</h4><div className="table-wrap"><table><thead><tr><th>الكود</th><th>الاسم</th><th>إجراء</th></tr></thead><tbody>{jobs.map(row=><tr key={row.id}><td>{row.code}</td><td>{row.name}</td><td><button type="button" className="secondary" onClick={()=>beginLookupEdit("job-titles",row)}>تعديل</button> <button type="button" className="secondary" disabled={lookupBusy} onClick={()=>void deactivateLookup("job-titles",row)}>تعطيل</button></td></tr>)}</tbody></table></div></div>}
      </div>}
      <div className="table-wrap"><table><thead><tr><th>الوردية</th><th>من</th><th>إلى</th><th>المدة</th><th>السماح</th><th>إجراء</th></tr></thead><tbody>{shifts.map(s=><tr key={s.id}><td>{s.name} · {s.code}</td><td>{s.start_time}</td><td>{s.end_time}{s.ends_next_day ? " (اليوم التالي)" : ""}</td><td>{Math.floor(s.duration_minutes/60)} ساعة و{s.duration_minutes%60} دقيقة</td><td>{s.grace_minutes} دقيقة</td><td>{canChangeShift && <><button type="button" className="secondary" onClick={()=>beginLookupEdit("shifts",s)}>تعديل</button> <button type="button" className="secondary" disabled={lookupBusy} onClick={()=>void deactivateLookup("shifts",s)}>تعطيل</button></>}</td></tr>)}{!shifts.length && <tr><td colSpan={6} className="empty">لا توجد ورديات معرفة.</td></tr>}</tbody></table></div>
      {lookupEdit && <form className="form-grid" onSubmit={saveLookupEdit}><h4 style={{gridColumn:"1/-1"}}>تعديل {lookupEdit.kind==="departments"?"الإدارة":lookupEdit.kind==="job-titles"?"الوظيفة":"الوردية"}</h4>
        <label>الكود<input required value={lookupEdit.code} onChange={e=>setLookupEdit(v=>v?({...v,code:e.target.value}):v)}/></label>
        <label>الاسم<input required value={lookupEdit.name} onChange={e=>setLookupEdit(v=>v?({...v,name:e.target.value}):v)}/></label>
        {lookupEdit.kind==="shifts" && <><label>من<input required type="time" value={lookupEdit.start_time||""} onChange={e=>setLookupEdit(v=>v?({...v,start_time:e.target.value}):v)}/></label><label>إلى<input required type="time" value={lookupEdit.end_time||""} onChange={e=>setLookupEdit(v=>v?({...v,end_time:e.target.value}):v)}/></label><label><input type="checkbox" checked={!!lookupEdit.ends_next_day} onChange={e=>setLookupEdit(v=>v?({...v,ends_next_day:e.target.checked}):v)}/> تنتهي في اليوم التالي</label><label>السماح بالتأخير<input type="number" min="0" max="360" value={lookupEdit.grace_minutes||"0"} onChange={e=>setLookupEdit(v=>v?({...v,grace_minutes:e.target.value}):v)}/></label></>}
        <label style={{gridColumn:"1/-1"}}>سبب التعديل<input value={lookupReason} onChange={e=>setLookupReason(e.target.value)}/></label>
        <div style={{gridColumn:"1/-1",display:"flex",gap:8}}><button className="primary" disabled={lookupBusy}>حفظ التعديل</button><button type="button" className="secondary" onClick={()=>setLookupEdit(null)}>إلغاء</button></div>
      </form>}
    </section>
    <section style={{marginTop:28}}><div className="panel-head"><div><h3>الحضور والانصراف</h3><p>تاريخ العمل هو تاريخ بداية الوردية، حتى لو تم الانصراف بعد منتصف الليل.</p></div></div>
      <div className="form-grid"><label>تاريخ العمل<input type="date" value={attendanceDate} onChange={e=>setAttendanceDate(e.target.value)}/></label><label>الموظف<select value={attendanceEmployeeId} onChange={e=>setAttendanceEmployeeId(e.target.value)}><option value="">اختر الموظف</option>{rows.filter(x=>x.employment_status==="active").map(x=><option key={x.id} value={x.id}>{x.employee_no} · {x.full_name}</option>)}</select></label><label>الوردية<select value={attendanceShiftId} onChange={e=>setAttendanceShiftId(e.target.value)}><option value="">اختر الوردية</option>{shifts.map(x=><option key={x.id} value={x.id}>{x.name} ({x.start_time} - {x.end_time}{x.ends_next_day ? " اليوم التالي" : ""})</option>)}</select></label></div>
      <div style={{display:"flex",gap:8,flexWrap:"wrap",margin:"12px 0"}}>{canAddAttendance && <button className="primary" type="button" disabled={attendanceBusy} onClick={()=>void attendanceAction("check_in")}>تسجيل حضور</button>}{canChangeAttendance && <button className="secondary" type="button" disabled={attendanceBusy} onClick={()=>void attendanceAction("check_out")}>تسجيل انصراف</button>}{canChangeAttendance && <><input aria-label="سبب الغياب" placeholder="سبب تسجيل الغياب" value={absenceReason} onChange={e=>setAbsenceReason(e.target.value)}/><button className="secondary" type="button" disabled={attendanceBusy||!absenceReason.trim()} onClick={()=>void markAbsent()}>تسجيل غياب</button></>}<button className="secondary" type="button" disabled={attendanceBusy} onClick={()=>void loadAttendance().catch(e=>setError(e.message))}>عرض سجل اليوم</button></div>
      {correctionId !== null && canChangeAttendance && <form className="form-grid" onSubmit={e=>{e.preventDefault();const row=attendanceRows.find(x=>x.id===correctionId);if(row)void saveAttendanceCorrection(row);}}><h4 style={{gridColumn:"1/-1"}}>تصحيح سجل الحضور</h4><label>وقت الحضور<input type="datetime-local" value={correctionDraft.check_in_at} onChange={e=>setCorrectionDraft(v=>({...v,check_in_at:e.target.value}))}/></label><label>وقت الانصراف<input type="datetime-local" value={correctionDraft.check_out_at} onChange={e=>setCorrectionDraft(v=>({...v,check_out_at:e.target.value}))}/></label><label style={{gridColumn:"1/-1"}}>سبب التصحيح<input required value={correctionDraft.reason} onChange={e=>setCorrectionDraft(v=>({...v,reason:e.target.value}))}/></label><div style={{gridColumn:"1/-1",display:"flex",gap:8}}><button className="primary" disabled={attendanceBusy}>حفظ التصحيح</button><button type="button" className="secondary" onClick={()=>setCorrectionId(null)}>إلغاء</button></div></form>}
      <div className="table-wrap"><table><thead><tr><th>الموظف</th><th>الوردية</th><th>الحالة</th><th>الحضور</th><th>الانصراف</th><th>إجراء</th></tr></thead><tbody>{attendanceRows.map(a=><tr key={a.id}><td>{a.employee_no} · {a.employee_name}</td><td>{a.shift_name}</td><td>{({present:"حاضر",absent:"غائب",incomplete:"بصمة غير مكتملة",leave:"إجازة",holiday:"عطلة"} as Record<string,string>)[a.attendance_status] || a.attendance_status}</td><td>{a.check_in_at ? new Date(a.check_in_at).toLocaleString("ar-EG") : "—"}</td><td>{a.check_out_at ? new Date(a.check_out_at).toLocaleString("ar-EG") : "—"}</td><td>{a.check_in_at && !a.check_out_at && canChangeAttendance ? <button className="secondary" type="button" disabled={attendanceBusy} onClick={()=>void attendanceAction("check_out",a)}>تسجيل الانصراف</button> : "—"} {canChangeAttendance && <button className="secondary" type="button" onClick={()=>beginAttendanceCorrection(a)}>تصحيح</button>}</td></tr>)}{!attendanceRows.length && <tr><td colSpan={6} className="empty">لم يتم تحميل سجلات لهذا اليوم. اضغط عرض سجل اليوم.</td></tr>}</tbody></table></div>
    </section>
    <div className="panel-head" style={{marginTop:24}}><h3>سجل الموظفين ({filtered.length})</h3><input placeholder="بحث بالاسم أو الكود أو الهاتف" value={query} onChange={e => setQuery(e.target.value)} /></div>
    <div className="table-wrap"><table><thead><tr><th>كود الموظف</th><th>الاسم</th><th>الإدارة / الوظيفة</th><th>تاريخ التعيين</th><th>الحالة</th><th>المرتب الأساسي</th><th>إجراء</th></tr></thead><tbody>
      {filtered.map(row => <tr key={row.id}><td>{row.employee_no}</td><td>{row.full_name}<small>{row.phone}</small></td><td>{row.department_name || "—"}<small>{row.job_title_name}</small></td><td>{row.hire_date}</td><td>{({active:"على رأس العمل",on_leave:"إجازة",suspended:"موقوف",terminated:"منتهي الخدمة"} as Record<string,string>)[row.employment_status] || row.employment_status}</td><td>{Number(row.basic_salary).toLocaleString("ar-EG",{style:"currency",currency:"EGP"})}</td><td>{canChangeEmployee && <button className="secondary" type="button" onClick={() => startEdit(row)}>تعديل</button>}</td></tr>)}
      {!filtered.length && <tr><td colSpan={7} className="empty">لا توجد سجلات موظفين.</td></tr>}
    </tbody></table></div>
  </section>;
}
