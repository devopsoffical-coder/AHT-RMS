import { Fragment, useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import { matchesSearch } from "./search";

type UserRow = { id: number; username: string; first_name: string; last_name: string; email: string; is_active: boolean; is_superuser: boolean; role_id: number | null; role_name: string; last_login: string | null };
type PermissionRow = { id: number; app_label: string; model: string; codename: string; name: string };
type RoleRow = { id: number; name: string; permission_ids: number[]; user_count: number };
type RolePayload = { roles: RoleRow[]; permissions: PermissionRow[] };

function csrfToken() {
  return document.cookie.split(";").map(x => x.trim()).find(x => x.startsWith("csrftoken="))?.split("=")[1] || "";
}
async function request<T>(url: string, method = "GET", body?: unknown): Promise<T> {
  const headers: Record<string, string> = {};
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (method !== "GET") headers["X-CSRFToken"] = csrfToken();
  const response = await fetch(url, { method, credentials: "same-origin", headers, body: body === undefined ? undefined : JSON.stringify(body) });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || data.detail || "تعذر تنفيذ العملية.");
  return data as T;
}

const moduleLabels: Record<string, string> = {
  branch: "الفروع", warehouse: "المخازن", customer: "العملاء", supplier: "الموردون",
  itemcategory: "تصنيفات الأصناف", unit: "الوحدات", item: "الأصناف",
  itemconsumptionrule: "سياسات الاستهلاك", itemconsumptiontier: "شرائح الاستهلاك",
  salesinvoice: "فواتير المبيعات", salesinvoiceline: "تفاصيل فواتير المبيعات",
  purchaseinvoice: "فواتير المشتريات", purchaseinvoiceline: "تفاصيل فواتير المشتريات",
  returnheader: "المرتجعات", returnline: "تفاصيل المرتجعات", returncalculation: "حسابات المرتجعات",
  customerbalancetransaction: "حركات أرصدة العملاء", customercreditusage: "استخدام أرصدة العملاء",
  customerrefund: "استرداد أرصدة العملاء", supplierbalancetransaction: "حركات أرصدة الموردين",
  suppliercreditsettlement: "تسويات أرصدة الموردين", supplierrefund: "استرداد أرصدة الموردين",
  stockmovement: "حركات المخزون", auditlog: "سجل التدقيق", financialaccount: "الخزائن والبنوك",
};
const actionLabels: Record<string, string> = { view: "عرض", add: "إضافة", change: "تعديل", delete: "حذف" };
function permissionLabel(permission: PermissionRow) {
  const action = permission.codename.split("_", 1)[0];
  return `${actionLabels[action] || permission.name} ${moduleLabels[permission.model] || permission.model}`;
}

export default function UserManagement() {
  const [users, setUsers] = useState<UserRow[]>([]);
  const [roles, setRoles] = useState<RoleRow[]>([]);
  const [permissions, setPermissions] = useState<PermissionRow[]>([]);
  const [view, setView] = useState<"users" | "roles">("users");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [query,setQuery] = useState("");
  const [roleQuery,setRoleQuery] = useState("");
  const [notice, setNotice] = useState("");
  const [userForm, setUserForm] = useState({ username: "", first_name: "", last_name: "", email: "", password: "", role_id: "" });
  const [editingUser, setEditingUser] = useState<number | null>(null);
  const [roleForm, setRoleForm] = useState({ id: 0, name: "", permission_ids: [] as number[] });

  const load = useCallback(async () => {
    setError("");
    try {
      const [userData, roleData] = await Promise.all([
        request<{ users: UserRow[] }>("/api/auth/users/"),
        request<RolePayload>("/api/auth/roles/"),
      ]);
      setUsers(userData.users);
      setRoles(roleData.roles);
      setPermissions(roleData.permissions);
    } catch (e) { setError(e instanceof Error ? e.message : "تعذر تحميل إدارة المستخدمين."); }
  }, []);
  useEffect(() => { void load(); }, [load]);

  const groupedPermissions = useMemo(() => permissions.reduce<Record<string, PermissionRow[]>>((all, permission) => {
    const key = permission.model;
    (all[key] ||= []).push(permission);
    return all;
  }, {}), [permissions]);

  const saveUser = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setBusy(true); setError(""); setNotice("");
    try {
      await request("/api/auth/users/", "POST", { ...userForm, role_id: userForm.role_id || null });
      setUserForm({ username: "", first_name: "", last_name: "", email: "", password: "", role_id: "" });
      setNotice("تم إنشاء المستخدم.");
      await load();
    } catch (e) { setError(e instanceof Error ? e.message : "تعذر إنشاء المستخدم."); }
    finally { setBusy(false); }
  };

  const updateUser = async (user: UserRow, changes: Record<string, unknown>) => {
    setBusy(true); setError(""); setNotice("");
    try {
      await request(`/api/auth/users/${user.id}/`, "PATCH", changes);
      setNotice("تم تحديث بيانات المستخدم.");
      await load();
    } catch (e) { setError(e instanceof Error ? e.message : "تعذر تحديث المستخدم."); }
    finally { setBusy(false); }
  };

  const saveRole = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setBusy(true); setError(""); setNotice("");
    try {
      await request("/api/auth/roles/", "POST", { ...roleForm, id: roleForm.id || undefined });
      setRoleForm({ id: 0, name: "", permission_ids: [] });
      setNotice("تم حفظ الدور وصلاحياته.");
      await load();
    } catch (e) { setError(e instanceof Error ? e.message : "تعذر حفظ الدور."); }
    finally { setBusy(false); }
  };

  return (
    <section className="panel" dir="rtl">
      <div className="panel-head">
        <div><span className="eyebrow">ACCESS CONTROL</span><h2>إدارة المستخدمين والصلاحيات</h2><p>إنشاء حسابات الموظفين وتحديد الأدوار والصلاحيات. لا يتم حذف الحسابات حتى لا تتأثر سجلات التدقيق.</p></div>
        <button className="secondary" onClick={() => void load()} disabled={busy}>تحديث ↻</button>
      </div>
      <div className="tabs" style={{ display: "flex", gap: 8, marginBottom: 18 }}>
        <button className={view === "users" ? "primary" : "secondary"} onClick={() => setView("users")}>المستخدمون ({users.length})</button>
        <button className={view === "roles" ? "primary" : "secondary"} onClick={() => setView("roles")}>الأدوار والصلاحيات ({roles.length})</button>
      </div>
      {error && <div className="alert" role="alert">{error}</div>}
      {notice && <div className="notice" role="status">{notice}</div>}

      {view === "users" ? <>
        <h3>إضافة مستخدم جديد</h3>
        <form onSubmit={saveUser} className="form-grid">
          <label>اسم المستخدم *<input required value={userForm.username} onChange={e => setUserForm(p => ({ ...p, username: e.target.value }))} /></label>
          <label>الاسم الأول / الكامل *<input required value={userForm.first_name} onChange={e => setUserForm(p => ({ ...p, first_name: e.target.value }))} /></label>
          <label>اسم العائلة<input value={userForm.last_name} onChange={e => setUserForm(p => ({ ...p, last_name: e.target.value }))} /></label>
          <label>البريد الإلكتروني<input type="email" value={userForm.email} onChange={e => setUserForm(p => ({ ...p, email: e.target.value }))} /></label>
          <label>كلمة المرور (14 حرفًا على الأقل) *<input type="password" minLength={14} required value={userForm.password} onChange={e => setUserForm(p => ({ ...p, password: e.target.value }))} /></label>
          <label>الدور الوظيفي<select value={userForm.role_id} onChange={e => setUserForm(p => ({ ...p, role_id: e.target.value }))}><option value="">بدون دور</option>{roles.map(role => <option key={role.id} value={role.id}>{role.name}</option>)}</select></label>
          <div style={{ gridColumn: "1 / -1" }}><button className="primary" disabled={busy || userForm.password.length < 14}>إنشاء المستخدم</button></div>
        </form>
        <input aria-label="بحث في المستخدمين" placeholder="بحث في المستخدمين..." value={query} onChange={e=>setQuery(e.target.value)}/><div className="table-wrap"><table><thead><tr><th>اسم المستخدم</th><th>الاسم</th><th>الدور</th><th>الحالة</th><th>آخر دخول</th><th>إجراءات</th></tr></thead>
          <tbody>{users.filter(user=>matchesSearch(user,query)).map(user => <Fragment key={user.id}><tr key={user.id}>
            <td>{user.username}{user.is_superuser && <small>مدير النظام الرئيسي</small>}</td>
            <td>{user.first_name} {user.last_name}</td><td>{user.role_name}</td>
            <td><span className="status">{user.is_active ? "نشط" : "معطل"}</span></td>
            <td>{user.last_login ? new Date(user.last_login).toLocaleString("ar-EG") : "لم يسجل الدخول"}</td>
            <td>{!user.is_superuser && <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
              <button className="secondary" disabled={busy} onClick={() => setEditingUser(editingUser === user.id ? null : user.id)}>تعديل</button>
              <button className="secondary" disabled={busy} onClick={() => void updateUser(user, { is_active: !user.is_active })}>{user.is_active ? "تعطيل" : "تفعيل"}</button>
              <button className="secondary" disabled={busy} onClick={() => { const password = window.prompt("أدخل كلمة المرور الجديدة (14 حرفًا على الأقل):"); if (password) void updateUser(user, { password }); }}>تغيير كلمة المرور</button>
            </div>}</td>
          </tr>
          {editingUser === user.id && <tr key={`edit-${user.id}`}><td colSpan={6}>
            <div className="form-grid">
              <label>الاسم<input defaultValue={user.first_name} id={`first-${user.id}`} /></label>
              <label>اسم العائلة<input defaultValue={user.last_name} id={`last-${user.id}`} /></label>
              <label>البريد الإلكتروني<input defaultValue={user.email} id={`email-${user.id}`} /></label>
              <label>الدور<select defaultValue={user.role_id || ""} id={`role-${user.id}`}><option value="">بدون دور</option>{roles.map(role => <option key={role.id} value={role.id}>{role.name}</option>)}</select></label>
              <div><button className="primary" disabled={busy} onClick={() => {
                const first = (document.getElementById(`first-${user.id}`) as HTMLInputElement).value;
                const last = (document.getElementById(`last-${user.id}`) as HTMLInputElement).value;
                const email = (document.getElementById(`email-${user.id}`) as HTMLInputElement).value;
                const role = (document.getElementById(`role-${user.id}`) as HTMLSelectElement).value;
                void updateUser(user, { first_name: first, last_name: last, email, role_id: role || null }).then(() => setEditingUser(null));
              }}>حفظ التعديلات</button></div>
            </div>
          </td></tr>}
          </Fragment>)}
          {!users.length && <tr><td colSpan={6} className="empty">لا يوجد مستخدمون.</td></tr>}</tbody>
        </table></div>
      </> : <>
        <div className="detail-grid" style={{ marginBottom: 20 }}>
          <div><small>الأدوار المسجلة</small><b>{roles.length}</b></div><div><small>الصلاحيات المتاحة داخل النظام</small><b>{permissions.length}</b></div>
        </div>
        <h3>{roleForm.id ? "تعديل الدور" : "إنشاء دور جديد"}</h3>
        <form onSubmit={saveRole}>
          <label>اسم الدور *<input required value={roleForm.name} onChange={e => setRoleForm(p => ({ ...p, name: e.target.value }))} /></label>
          <h3>الصلاحيات</h3>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(230px,1fr))", gap: 12 }}>
            {Object.entries(groupedPermissions).map(([model, rows]) => <div key={model} className="settings-card">
              <strong>{moduleLabels[model] || model}</strong>
              {rows.map(permission => <label key={permission.id} style={{ display: "flex", alignItems: "center", gap: 8, marginTop: 8 }}>
                <input type="checkbox" checked={roleForm.permission_ids.includes(permission.id)} onChange={e => setRoleForm(p => ({ ...p, permission_ids: e.target.checked ? [...p.permission_ids, permission.id] : p.permission_ids.filter(id => id !== permission.id) }))} />
                <span>{permissionLabel(permission)}</span>
              </label>)}
            </div>)}
          </div>
          <div style={{ display: "flex", gap: 8, marginTop: 16 }}>
            <button className="primary" disabled={busy || !roleForm.name.trim()}>حفظ الدور والصلاحيات</button>
            <button type="button" className="secondary" onClick={() => setRoleForm({ id: 0, name: "", permission_ids: [] })}>إلغاء</button>
          </div>
        </form>
        <input aria-label="بحث في الأدوار" placeholder="بحث في الأدوار..." value={roleQuery} onChange={e=>setRoleQuery(e.target.value)}/><div className="table-wrap" style={{ marginTop: 22 }}><table><thead><tr><th>الدور</th><th>عدد المستخدمين</th><th>عدد الصلاحيات</th><th>إجراء</th></tr></thead><tbody>
          {roles.filter(role=>matchesSearch(role,roleQuery)).map(role => <tr key={role.id}><td>{role.name}</td><td>{role.user_count}</td><td>{role.permission_ids.length}</td><td><button className="secondary" onClick={() => setRoleForm({ id: role.id, name: role.name, permission_ids: role.permission_ids })}>تعديل الدور</button></td></tr>)}
          {!roles.length && <tr><td colSpan={4} className="empty">لم يتم إنشاء أدوار بعد.</td></tr>}
        </tbody></table></div>
      </>}
    </section>
  );
}
