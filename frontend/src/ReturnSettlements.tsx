import { useCallback, useEffect, useMemo, useState } from "react";
import { matchesSearch } from "./search";

type ReturnRow = {
  return_id: number; return_no: string; customer_id: number; customer_name: string;
  posted_at: string | null; entitlement_amount: string; settled: boolean;
  settlement_no: string | null; cash_amount: string; goods_amount: string; remaining_credit: string;
};
type Account = { id: number; code: string; name: string; account_type: "cash" | "bank"; currency_code: string; balance: string; is_active: boolean };
type Item = { id: number; code: string; name: string; model?: string; default_sale_price?: string | null; default_cost_price?: string | null };
type Warehouse = { id: number; branch_id: number; code: string; name: string };
type StockRow = { warehouse_id: number; item_id: number; on_hand_quantity: string };
type GoodsLine = { item_id: string; warehouse_id: string; quantity: string; unit_sale_price: string };
type Settlement = {
  id: number; voucher_no: string; entitlement_amount: string; cash_amount: string;
  goods_amount: string; remaining_credit: string; status: string;
  goods_lines: Array<{ id: number; item_id: number; item_code: string; item_name: string; item_model: string; warehouse_id: number; warehouse_name: string; quantity: string; unit_sale_price: string; line_total: string; unit_cost: string }>;
  cash_movements: Array<{ id: number; account_id: number; account_code: string; account_name: string; amount: string; reference_no: string }>;
};
type Detail = {
  return_id: number; return_no: string; branch_id: number; customer_id: number; customer_name: string;
  status: string; entitlement_amount: string; available_credit: string; settlement: Settlement | null;
};

function csrf() {
  return document.cookie.split("; ").find(x => x.startsWith("csrftoken="))?.split("=")[1] || "";
}
function token() {
  return typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
    ? crypto.randomUUID() : `${Date.now()}-${Math.random().toString(36).slice(2)}`;
}
async function api<T>(url: string, options: RequestInit = {}): Promise<T> {
  const headers = new Headers(options.headers || {});
  if (options.body) headers.set("Content-Type", "application/json");
  const csrfToken = csrf();
  if (csrfToken && options.method && options.method !== "GET") headers.set("X-CSRFToken", csrfToken);
  const response = await fetch(url, { ...options, headers, credentials: "same-origin" });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || data.detail || "تعذر تنفيذ العملية.");
  return data as T;
}
const money = (value: number | string) => new Intl.NumberFormat("ar-EG", {
  style: "currency", currency: "EGP", maximumFractionDigits: 2,
}).format(Number(value || 0));

export default function ReturnSettlements() {
  const [rows, setRows] = useState<ReturnRow[]>([]);
  const [accounts, setAccounts] = useState<Account[]>([]);
  const [items, setItems] = useState<Item[]>([]);
  const [warehouses, setWarehouses] = useState<Warehouse[]>([]);
  const [stock, setStock] = useState<StockRow[]>([]);
  const [detail, setDetail] = useState<Detail | null>(null);
  const [cashAmount, setCashAmount] = useState("0");
  const [accountId, setAccountId] = useState("");
  const [goodsLines, setGoodsLines] = useState<GoodsLine[]>([]);
  const [busy, setBusy] = useState(false);
  const [query,setQuery] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const load = useCallback(async () => {
    setError("");
    try {
      const [returnRows, accountRows, itemRows, warehouseRows, stockRows] = await Promise.all([
        api<ReturnRow[]>("/api/return-settlements/"),
        api<Account[]>("/api/financial-accounts/"),
        api<Item[]>("/api/lookups/?kind=items"),
        api<Warehouse[]>("/api/lookups/?kind=warehouses"),
        api<StockRow[]>("/api/stock/"),
      ]);
      setRows(returnRows);
      setAccounts(accountRows.filter(x => x.is_active && x.currency_code === "EGP"));
      setItems(itemRows);
      setWarehouses(warehouseRows);
      setStock(stockRows);
    } catch (e) {
      setError(e instanceof Error ? e.message : "تعذر تحميل بيانات التسويات.");
    }
  }, []);

  useEffect(() => { void load(); }, [load]);

  const open = async (id: number) => {
    setError(""); setNotice("");
    try {
      const data = await api<Detail>(`/api/return-settlements/?return_id=${id}`);
      setDetail(data);
      setCashAmount("0");
      setAccountId("");
      setGoodsLines([{ item_id: "", warehouse_id: "", quantity: "1", unit_sale_price: "" }]);
    } catch (e) {
      setError(e instanceof Error ? e.message : "تعذر فتح المرتجع.");
    }
  };

  const goodsTotal = useMemo(() => goodsLines.reduce((sum, line) => {
    const quantity = Number(line.quantity || 0);
    const price = Number(line.unit_sale_price || 0);
    return sum + (Number.isFinite(quantity * price) ? quantity * price : 0);
  }, 0), [goodsLines]);
  const cash = Number(cashAmount || 0);
  const entitlement = Number(detail?.entitlement_amount || 0);
  const remaining = Math.max(0, entitlement - cash - goodsTotal);
  const customerDifference = Math.max(0, cash + goodsTotal - entitlement);
  const overLimit = cash < 0 || goodsTotal < 0 || customerDifference > 0.0001;

  const available = (itemId: string, warehouseId: string) => {
    const row = stock.find(x => x.item_id === Number(itemId) && x.warehouse_id === Number(warehouseId));
    return Number(row?.on_hand_quantity || 0);
  };

  const submit = async () => {
    if (!detail || detail.settlement) return;
    setError(""); setNotice("");
    if (cash > 0 && !accountId) { setError("اختار الخزينة أو البنك اللي هيتصرف منه المبلغ."); return; }
    if (overLimit) { setError("إجمالي النقد والبضاعة أكبر من مستحق المرتجع."); return; }
    const lines = goodsLines.filter(x => x.item_id && x.warehouse_id && x.quantity && x.unit_sale_price);
    if (goodsLines.some(x => (x.item_id || x.warehouse_id || x.unit_sale_price) && !(x.item_id && x.warehouse_id && x.quantity && x.unit_sale_price))) {
      setError("أكمل بيانات كل بند بضاعة بديلة أو احذف البند الفارغ."); return;
    }
    if (cash <= 0 && lines.length === 0) { setError("أدخل مبلغًا نقديًا أو أضف بضاعة بديلة."); return; }
    for (const line of lines) {
      if (Number(line.quantity) <= 0 || Number(line.unit_sale_price) <= 0) {
        setError("الكمية وسعر البيع المعتمد يجب أن يكونا أكبر من صفر."); return;
      }
      const availableQty = available(line.item_id, line.warehouse_id);
      if (Number(line.quantity) > availableQty) {
        const item = items.find(x => x.id === Number(line.item_id));
        setError(`الكمية المطلوبة من ${item?.name || "الصنف"} أكبر من المتاح (${availableQty}).`); return;
      }
    }
    setBusy(true);
    try {
      const result = await api<Settlement>("/api/return-settlements/", {
        method: "POST",
        body: JSON.stringify({
          return_id: detail.return_id,
          cash_amount: cashAmount || "0",
          financial_account_id: cash > 0 ? Number(accountId) : null,
          goods_lines: lines.map(x => ({
            item_id: Number(x.item_id), warehouse_id: Number(x.warehouse_id),
            quantity: x.quantity, unit_sale_price: x.unit_sale_price,
          })),
          idempotency_key: token(),
        }),
      });
      await load();
      const refreshed = await api<Detail>(`/api/return-settlements/?return_id=${detail.return_id}`);
      setDetail(refreshed);
      setNotice(`تم تسجيل التسوية ${result.voucher_no} بنجاح.`);
    } catch (e) {
      setError(e instanceof Error ? e.message : "تعذر حفظ التسوية.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="panel">
      <div className="panel-head">
        <div><span className="eyebrow">RETURN SETTLEMENT</span><h2>تسوية مستحقات المرتجعات</h2>
          <p>رد نقدي من الخزينة أو البنك، أو صرف بضاعة بديلة، أو الجمع بينهما مع الاحتفاظ بالفرق كرصيد للعميل.</p>
        </div>
        <button className="secondary" onClick={() => void load()} disabled={busy}>تحديث القائمة</button>
      </div>
      {error && <div className="alert"><span>{error}</span><button onClick={() => setError("")}>إغلاق</button></div>}
      {notice && <div className="notice"><span>{notice}</span></div>}
      <input aria-label="بحث شامل" placeholder="بحث شامل..." value={query} onChange={e=>setQuery(e.target.value)}/>
      <div className="table-wrap">
        <table>
          <thead><tr><th>رقم المرتجع</th><th>العميل</th><th>المستحق بعد الاستهلاك</th><th>النقدي</th><th>البضاعة</th><th>الرصيد المتبقي</th><th>الحالة</th><th>الإجراء</th></tr></thead>
          <tbody>
            {rows.filter(row=>matchesSearch(row,query)).map(row => <tr key={row.return_id}>
              <td><b>{row.return_no}</b></td><td>{row.customer_name}</td><td>{money(row.entitlement_amount)}</td>
              <td>{money(row.cash_amount)}</td><td>{money(row.goods_amount)}</td><td>{money(row.remaining_credit)}</td>
              <td>{row.settled ? "تمت التسوية" : "بانتظار التسوية"}</td>
              <td><button className="small-primary" onClick={() => void open(row.return_id)}>{row.settled ? "عرض التسوية" : "تسوية المرتجع"}</button></td>
            </tr>)}
            {rows.length === 0 && <tr><td colSpan={8}>لا توجد مرتجعات مبيعات مرحلة حتى الآن.</td></tr>}
          </tbody>
        </table>
      </div>

      {detail && (
        <div className="create-box">
          <div className="panel-head"><div><span className="eyebrow">SETTLEMENT DETAILS</span><h3>{detail.return_no}</h3><p>العميل: {detail.customer_name}</p></div>
            <button className="secondary" onClick={() => setDetail(null)}>إغلاق</button>
          </div>
          <div className="detail-grid">
            <div><small>مستحق العميل بعد الاستهلاك</small><b>{money(detail.entitlement_amount)}</b></div>
            <div><small>الرصيد المتاح حاليًا</small><b>{money(detail.available_credit)}</b></div>
            <div><small>المتبقي بعد التسوية المقترحة</small><b>{money(remaining)}</b></div>
            <div><small>فرق مطلوب من العميل عند زيادة قيمة البديل</small><b>{money(customerDifference)}</b></div>
          </div>
          {customerDifference > 0.0001 && !detail.settlement && (
            <div className="alert" role="alert">
              قيمة النقد والبضاعة البديلة أعلى من مستحق المرتجع بمبلغ {money(customerDifference)}.
              يجب تحصيل الفرق وتسجيله محاسبيًا أو تعديل بنود البديل قبل اعتماد التسوية؛ النظام يمنع ترحيل تسوية تتجاوز مستحق العميل.
            </div>
          )}
          {detail.settlement ? (
            <>
              <div className="calc-summary">
                <b>تم اعتماد التسوية رقم {detail.settlement.voucher_no}</b>
                <span>رد نقدي: {money(detail.settlement.cash_amount)}</span>
                <span>بضاعة بديلة: {money(detail.settlement.goods_amount)}</span>
                <span>رصيد متبقٍ للعميل: {money(detail.settlement.remaining_credit)}</span>
              </div>
              {detail.settlement.goods_lines.length > 0 && <div className="table-wrap"><table>
                <thead><tr><th>الصنف</th><th>المخزن</th><th>الكمية</th><th>سعر البيع المعتمد</th><th>القيمة</th></tr></thead>
                <tbody>{detail.settlement.goods_lines.map(line => <tr key={line.id}>
                  <td>{line.item_code} - {line.item_name}{line.item_model ? ` · ${line.item_model}` : ""}</td><td>{line.warehouse_name}</td><td>{line.quantity}</td>
                  <td>{money(line.unit_sale_price)}</td><td>{money(line.line_total)}</td>
                </tr>)}</tbody>
              </table></div>}
              {detail.settlement.cash_movements.map(m => <p key={m.id}>صرف نقدي من {m.account_code} - {m.account_name}: {money(m.amount)} · {m.reference_no}</p>)}
            </>
          ) : (
            <>
              <h3>أولًا: رد نقدي</h3>
              <div className="form-grid">
                <label>المبلغ النقدي (جنيه)<input type="number" min="0" step="0.01" value={cashAmount} onChange={e => setCashAmount(e.target.value)} /></label>
                <label>الخزينة أو البنك
                  <select value={accountId} onChange={e => setAccountId(e.target.value)}>
                    <option value="">بدون صرف نقدي</option>
                    {accounts.map(account => <option key={account.id} value={account.id}>{account.code} - {account.name} ({account.account_type === "cash" ? "خزينة" : "بنك"}) · الرصيد {money(account.balance)}</option>)}
                  </select>
                </label>
              </div>
              <h3>ثانيًا: بضاعة بديلة</h3>
              <p className="field-hint">سعر البيع المعتمد يُسجل كسعر ثابت في مستند التسوية، ويُخصم الصنف من المخزون بالتكلفة الفعلية المحسوبة من حركات المخزن.</p>
              {goodsLines.map((line, index) => (
                <div className="form-grid" key={index}>
                  <label>الصنف<select value={line.item_id} onChange={e => setGoodsLines(current => current.map((x, i) => i === index ? { ...x, item_id: e.target.value, unit_sale_price: items.find(item => String(item.id) === e.target.value)?.default_sale_price ?? "" } : x))}>
                    <option value="">اختر الصنف</option>{items.map(item => <option key={item.id} value={item.id}>{item.code} - {item.name}{item.model ? ` · ${item.model}` : ""} · بيع: {item.default_sale_price != null ? money(item.default_sale_price) : "—"} · تكلفة: {item.default_cost_price != null ? money(item.default_cost_price) : "—"}</option>)}
                  </select></label>
                  <label>المخزن<select value={line.warehouse_id} onChange={e => setGoodsLines(current => current.map((x, i) => i === index ? { ...x, warehouse_id: e.target.value } : x))}>
                    <option value="">اختر المخزن</option>{warehouses.filter(warehouse => warehouse.branch_id === detail.branch_id).map(warehouse => <option key={warehouse.id} value={warehouse.id}>{warehouse.code} - {warehouse.name}</option>)}
                  </select></label>
                  <label>الكمية<input type="number" min="0.001" step="0.001" value={line.quantity} onChange={e => setGoodsLines(current => current.map((x, i) => i === index ? { ...x, quantity: e.target.value } : x))} /></label>
                  <label>سعر البيع المعتمد<input type="number" min="0.01" step="0.01" value={line.unit_sale_price} onChange={e => setGoodsLines(current => current.map((x, i) => i === index ? { ...x, unit_sale_price: e.target.value } : x))} /></label>
                  <div className="field-hint">المتاح: {line.item_id && line.warehouse_id ? available(line.item_id, line.warehouse_id) : "—"}</div>
                  <button className="secondary" type="button" onClick={() => setGoodsLines(current => current.filter((_, i) => i !== index))}>حذف البند</button>
                </div>
              ))}
              <button className="secondary" type="button" onClick={() => setGoodsLines(current => [...current, { item_id: "", warehouse_id: "", quantity: "1", unit_sale_price: "" }])}>＋ إضافة صنف بديل</button>
              <div className="calc-summary">
                <span>قيمة البضاعة: {money(goodsTotal)}</span>
                <span>المبلغ النقدي: {money(cash || 0)}</span>
                <b>إجمالي التسوية: {money((cash || 0) + goodsTotal)}</b>
                <span>الرصيد الذي سيظل للعميل: {money(remaining)}</span>
                {overLimit && <small>إجمالي التسوية تجاوز مستحق المرتجع.</small>}
              </div>
              <button className="primary" disabled={busy || overLimit || (cash <= 0 && goodsTotal <= 0)} onClick={() => void submit()}>
                {busy ? "جارٍ حفظ التسوية..." : "اعتماد وحفظ التسوية"}
              </button>
            </>
          )}
        </div>
      )}
    </section>
  );
}
