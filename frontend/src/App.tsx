import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import MasterData from "./MasterData";
import { matchesSearch } from "./search";
import ReturnPieceFields, { type PieceInput } from "./ReturnPieceFields";
import DetailedReports from "./DetailedReports";
import Invoices from "./Invoices";
import PartyBalances from "./PartyBalances";
import PartySettlements from "./PartySettlements";
import FinancialAccounts from "./FinancialAccounts";
import Maintenance from "./Maintenance";
import AIAssistant from "./AIAssistant";
import UserManagement from "./UserManagement";
import NetworkSettings from "./NetworkSettings";
import HREmployees from "./HREmployees";
import HROperations from "./HROperations";
import ReturnSettlements from "./ReturnSettlements";
import { themes, readTheme, applyTheme } from "./themes";

type FinancialAccountOption = { id: number; code: string; name: string; account_type: "cash" | "bank"; currency_code: string; balance: string; is_active: boolean };
type Summary = { received_returns: number; inspecting_returns: number; pending_customer_due: string; customer_credit_total: string; supplier_credit_total: string };
type StockRow = { branch_id: number; branch_name: string; warehouse_id: number; warehouse_name: string; item_id: number; item_code: string; item_name: string; item_model?: string; on_hand_quantity: string; average_unit_cost: string; stock_value: string };
type StockMovementRow = { id: number; created_at: string; movement_type: string; quantity: string; direction: number; unit_cost: string; reference_no: string | null; item_code: string; item_name: string; item_model?: string; warehouse_name: string; signed_quantity: string; movement_value: string };
type ReportSummary = { total_returns: number; accepted_quantity: string; rejected_quantity: string; customer_due: string; consumption_total: string; supplier_credit_total: string };
type ReportRow = { id: number; return_no: string; return_type: "sales" | "purchase"; status: string; request_date: string; party_name: string; branch_name: string; accepted_quantity: string; rejected_quantity: string; customer_due: string; consumption_total: string; supplier_credit_total: string };
type ReturnRow = { id: number; return_no: string; return_type: "sales" | "purchase"; status: string; request_date: string; customer: string | null; supplier: string | null; branch: string; source_type?: "invoice" | "external" | "manual" };
type InvoiceLine = { source_line_id: number; item_id: number; item_code: string; item_name: string; item_model?: string; quantity: string; unit_price: string; available_quantity: string };
type Invoice = { id: number; invoice_no: string; invoice_date: string; branch_id: number; party_id?: number; party_name: string; lines: InvoiceLine[] };
type Branch = { id: number; code: string; name: string };
type Warehouse = { id: number; branch_id: number; code: string; name: string };
type Customer = { id: number; code: string; name: string; phone: string | null };
type CustomerCreditMovement = { id: number; created_at: string | null; transaction_type: string; description: string; amount: string; direction: number; signed_amount: string; balance_after: string; reference_no: string | null; notes: string | null; return_no: string | null; document_reference: string | null; refund_no: string | null; payment_method: string | null };
type Supplier = { id: number; code: string; name: string; phone: string | null };
type Item = { id: number; code: string; name: string; model?: string; unit_id: number; default_sale_price?: string | null; default_cost_price?: string | null; supplier_ids?: number[] };
type PolicyTier = { month_number: number; value_type: "percent" | "fixed"; value: string };
type Policy = { id: number; item_id: number; item_code: string; item_name: string; item_model?: string; effective_from: string; effective_to: string | null; is_active: boolean; tiers: PolicyTier[]; history: { at: string; user: string | null; before: unknown; after: unknown }[] };
type ReturnLine = { source_invoice_id?: number | null; external_invoice_no?: string | null; original_invoice_date?: string | null; pieces?: { id: number; piece_code: string; source_piece_code?: string | null; production_date: string | null; supplier_id: number | null; supplier_name: string | null; consumption_date_basis?: string; consumption_amount?: string | null; inspection_status: string; rejection_reason: string | null }[]; id: number; item_id: number; item_name: string; item_model?: string; item_code: string; original_unit_price: string; original_unit_cost: string | null; source_customer_return_line_id?: number; requested_quantity: string; accepted_quantity: string; rejected_quantity: string; rejection_reason: string | null; calculation: null | { accepted_gross: string; consumption_amount: string; customer_due: string; applied_tier: number | null; elapsed_months: number; consumption_type: string | null; consumption_rate_or_unit: string; invoice_date_snapshot: string; calculation_date: string; manual_reason: string | null } };
type ReturnDetail = { id: number; return_no: string; return_type: string; status: string; request_date: string; original_invoice_no: string; original_invoice_date?: string | null; no_invoice_reason?: string | null; notes?: string | null; warehouse_id: number; supplier_id?: number | null; lines: ReturnLine[] };
type PostedPieceAddDraft = { status: "accepted" | "rejected"; reason: string; production_date: string; consumption_date_basis: "invoice" | "production"; manual_consumption_amount: string; manual_reason: string; source_customer_piece_id: string; supplier_id: string };
type CustomerReturnSource = { id:number; item_id:number; return_no:string; item_name:string; available_quantity:string; eligible_piece_codes:string[]; available_pieces:{id:number;piece_code:string;production_date:string|null}[] };
type ManualReturnLine = { rowId: number; invoiceGroup?: number; item_id: string; quantity: string; unit_price: string; unit_cost: string; external_invoice_no?: string; original_invoice_date?: string };

const labels: Record<string, string> = { received: "مستلم", inspecting: "قيد الفحص", calculated: "تم الحساب", approved: "معتمد", posted: "مرحّل", rejected: "مرفوض", cancelled: "ملغي" };
const money = (v: string | number) => new Intl.NumberFormat("ar-EG", { style: "currency", currency: "EGP", maximumFractionDigits: 2 }).format(Number(v || 0));
function exportReturnsReport(rows: ReportRow[]) {
  const headers = ["رقم المرتجع","النوع","العميل / المورد","الفرع","التاريخ","الحالة","الكمية المقبولة","الكمية المرفوضة","مستحق العميل","استهلاك المرتجعات","مستحق المورد"];
  const escapeCell = (value: string) => {
    const safe = ["=", "+", "@", "-", "\\t", "\\r"].some(prefix => value.startsWith(prefix)) ? "'" + value : value;
    return '"' + safe.replace(/"/g, '""') + '"';
  };
  const lines = rows.map(row => [row.return_no, row.return_type === "sales" ? "مبيعات" : "مشتريات", row.party_name, row.branch_name, row.request_date, labels[row.status] || row.status, row.accepted_quantity, row.rejected_quantity, row.customer_due, row.consumption_total, row.supplier_credit_total].map(value => escapeCell(String(value))).join(","));
  const blob = new Blob(["\uFEFF", [headers.map(escapeCell).join(","), ...lines].join("\r\n")], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = "aht-rms-returns-" + localDate() + ".csv";
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
function localDate() { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,"0")}-${String(d.getDate()).padStart(2,"0")}`; }
function monthStartDate() { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,"0")}-01`; }
function csrf() { return document.cookie.split("; ").find(x => x.startsWith("csrftoken="))?.split("=")[1] || ""; }
function newIdempotencyToken() {
  return typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
    ? crypto["randomUUID"]()
    : `${Date.now()}-${Math.random().toString(36).slice(2)}`;
}

async function api<T>(url: string, options: RequestInit = {}): Promise<T> {
  const headers = new Headers(options.headers || {});
  if (options.body) headers.set("Content-Type", "application/json");
  const token = csrf();
  if (token && options.method && options.method !== "GET") headers.set("X-CSRFToken", token);
  const response = await fetch(url, { ...options, headers, credentials: "same-origin" });
  const data = await response.json().catch(() => ({}));
  if (response.status === 401) throw new Error("انتهت جلسة الدخول. سجّل الدخول مرة أخرى.");
  if (response.status === 403) throw new Error("ليس لديك صلاحية لتنفيذ هذا الإجراء.");
  if (!response.ok) throw new Error(data.error || data.detail || "حدث خطأ أثناء تنفيذ الطلب.");
  return data as T;
}

function DashboardApp({ isSuperuser, permissions }: { isSuperuser: boolean; permissions: string[] }) {
  const [theme, setTheme] = useState(readTheme);
  const [tab, setTab] = useState("dashboard");
  const [returnsMenuOpen, setReturnsMenuOpen] = useState(false);
  const isReturnsTab = ["returns", "return-settlements", "inspection", "credit", "settlements", "party-balances", "supplier-credit", "reports"].includes(tab);
  useEffect(() => { if (isReturnsTab) setReturnsMenuOpen(true); }, [isReturnsTab]);
  const hasPermission = (code: string) => isSuperuser || permissions.includes(`core.${code}`);
  const canCreateReturn = ["add_returnheader", "view_branch", "view_warehouse", "view_customer", "view_supplier",
    "view_item", "view_salesinvoice", "view_purchaseinvoice", "view_returnline"].every(hasPermission);
  const balanceTypes = useMemo(() => [
    ...(hasPermission("view_customerbalancetransaction") ? ["customers" as const] : []),
    ...(hasPermission("view_supplierbalancetransaction") ? ["suppliers" as const] : []),
  ], [permissions, isSuperuser]);
  const settlementTypes = useMemo(() => [
    ...(hasPermission("view_customerbalancetransaction") && hasPermission("change_customerbalancetransaction") &&
        hasPermission("view_customer") && hasPermission("view_salesinvoice") ? ["customers" as const] : []),
    ...(hasPermission("view_supplierbalancetransaction") && hasPermission("change_supplierbalancetransaction") &&
        hasPermission("view_supplier") && hasPermission("view_purchaseinvoice") ? ["suppliers" as const] : []),
  ], [permissions, isSuperuser]);
  const visibleTabs = useMemo(() => {
    const tabs = new Set<string>(["settings"]);
    if (hasPermission("view_returnheader")) {
      tabs.add("dashboard"); tabs.add("returns"); tabs.add("reports");
    }
    if (hasPermission("view_returnheader") && hasPermission("change_returnheader")) tabs.add("inspection");
    if (hasPermission("view_returnheader") && hasPermission("change_returnheader") &&
        hasPermission("view_financialaccount") && hasPermission("view_item") &&
        hasPermission("view_warehouse") && hasPermission("view_stockmovement")) tabs.add("return-settlements");
    if (["view_salesinvoice", "view_purchaseinvoice", "view_customer", "view_supplier", "view_branch", "view_warehouse", "view_item"]
        .every(hasPermission) && ["add_salesinvoice", "add_purchaseinvoice", "change_salesinvoice", "change_purchaseinvoice"].every(hasPermission)) tabs.add("invoices");
    if (hasPermission("view_customerbalancetransaction") && hasPermission("change_customerbalancetransaction") &&
        hasPermission("view_customer") && hasPermission("view_financialaccount")) tabs.add("credit");
    if (hasPermission("view_supplierbalancetransaction") && hasPermission("change_supplierbalancetransaction") &&
        hasPermission("view_supplier") && hasPermission("view_financialaccount") &&
        hasPermission("view_item") && hasPermission("view_warehouse")) tabs.add("supplier-credit");
    if (balanceTypes.length) tabs.add("party-balances");
    if (settlementTypes.length && hasPermission("view_financialaccount")) tabs.add("settlements");
    if (["view_branch", "view_warehouse", "view_customer", "view_supplier", "view_item", "view_itemcategory", "view_unit",
         "add_branch", "change_branch", "add_warehouse", "change_warehouse", "add_customer", "change_customer",
         "add_supplier", "change_supplier", "add_item", "change_item", "add_itemcategory", "change_itemcategory",
         "add_unit", "change_unit"].every(hasPermission)) tabs.add("master");
    if (["view_itemconsumptionrule", "view_item", "add_itemconsumptionrule", "change_itemconsumptionrule"].every(hasPermission)) tabs.add("policies");
    if (["view_financialaccount", "add_financialaccount", "change_financialaccount"].every(hasPermission)) tabs.add("financial-accounts");
    if (hasPermission("view_stockmovement")) tabs.add("stock");
    if (isSuperuser) { tabs.add("users"); tabs.add("network-settings"); tabs.add("maintenance"); }
    if (["view_hremployee", "view_hrdepartment", "view_hrjobtitle", "view_hrworkshift", "view_hrattendancerecord"].every(hasPermission)) tabs.add("hr-employees");
    if (["view_hremployee", "view_hradvance", "view_hrpenalty", "view_hrleaverequest", "view_hrpayrollperiod", "view_hrpayrollentry"].every(hasPermission)) tabs.add("hr-operations");
    return tabs;
  }, [permissions, isSuperuser, balanceTypes, settlementTypes]);
  useEffect(() => {
    if (!visibleTabs.has(tab)) setTab(visibleTabs.values().next().value || "settings");
  }, [visibleTabs, tab]);
  const [summary, setSummary] = useState<Summary | null>(null);
  const [returns, setReturns] = useState<ReturnRow[]>([]);
  const [branches, setBranches] = useState<Branch[]>([]);
  const [warehouses, setWarehouses] = useState<Warehouse[]>([]);
  const [customers, setCustomers] = useState<Customer[]>([]);
  const [suppliers, setSuppliers] = useState<Supplier[]>([]);
  const [items, setItems] = useState<Item[]>([]);
  const [policies, setPolicies] = useState<Policy[]>([]);
  const [policyItemId, setPolicyItemId] = useState("");
  const [policyEffectiveFrom, setPolicyEffectiveFrom] = useState("");
  const [policyEffectiveTo, setPolicyEffectiveTo] = useState("");
  const [policyEditId, setPolicyEditId] = useState<number | null>(null);
  const [policyTiers, setPolicyTiers] = useState<PolicyTier[]>(Array.from({ length: 12 }, (_, i) => ({ month_number: i + 1, value_type: "percent", value: "0" })));
  const [creditCustomerId, setCreditCustomerId] = useState("");
  const [creditSupplierId, setCreditSupplierId] = useState("");
  const [customerActionKey, setCustomerActionKey] = useState<string | null>(null);
  const [supplierActionKey, setSupplierActionKey] = useState<string | null>(null);
  const [supplierCreditBalance, setSupplierCreditBalance] = useState<string | null>(null);
  const [creditBalance, setCreditBalance] = useState<string | null>(null);
  const [creditOpeningBalance, setCreditOpeningBalance] = useState<string | null>(null);
  const [creditTransactions, setCreditTransactions] = useState<CustomerCreditMovement[]>([]);
  const [customerFinancialAccounts, setCustomerFinancialAccounts] = useState<FinancialAccountOption[]>([]);
  const [customerFinancialAccountId, setCustomerFinancialAccountId] = useState("");
  const [creditAmount, setCreditAmount] = useState("");
  const [creditReference, setCreditReference] = useState("");
  const [supplierGoodsItemId, setSupplierGoodsItemId] = useState("");
  const [supplierGoodsWarehouseId, setSupplierGoodsWarehouseId] = useState("");
  const [supplierGoodsQuantity, setSupplierGoodsQuantity] = useState("");
  const [supplierGoodsUnitCost, setSupplierGoodsUnitCost] = useState("");
  const [supplierFinancialAccounts, setSupplierFinancialAccounts] = useState<FinancialAccountOption[]>([]);
  const [supplierFinancialAccountId, setSupplierFinancialAccountId] = useState("");

  const [paymentMethod, setPaymentMethod] = useState("cash");
  const [notice, setNotice] = useState("");
  const [manualInputs, setManualInputs] = useState<Record<number, { amount: string; reason: string; date_basis?: string }>>({});
  const [consumptionCalculationDate, setConsumptionCalculationDate] = useState(localDate());
  const [pieceManualInputs, setPieceManualInputs] = useState<Record<number, { amount: string; reason: string; date_basis?: string }>>({});
  const [selected, setSelected] = useState<ReturnDetail | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [newOpen, setNewOpen] = useState(false);
  const [pieceInputs, setPieceInputs] = useState<Record<string, PieceInput[] | undefined>>({});
  const [returnType, setReturnType] = useState<"sales" | "purchase">("sales");
  const [sourceMode, setSourceMode] = useState<"invoice" | "external" | "none">("invoice");
  const [manualPartyId, setManualPartyId] = useState("");
  const [manualBranchId, setManualBranchId] = useState("");
  const [manualInvoiceDate, setManualInvoiceDate] = useState(localDate());
  const [manualInvoiceNo, setManualInvoiceNo] = useState("");
  const [manualReason, setManualReason] = useState("");
  const [reversalReason, setReversalReason] = useState("");
  const [adminNotes, setAdminNotes] = useState("");
  const [adminNotesReason, setAdminNotesReason] = useState("");
  const [adminReferences, setAdminReferences] = useState<Record<string, {oldNo: string; date: string; value: string; reason: string}>>({});
  const [postedPieceDrafts, setPostedPieceDrafts] = useState<Record<number, {inspection_status: string; rejection_reason: string; piece_code: string; production_date: string; manual_consumption_amount: string; manual_reason: string}>>({});
  const [postedCorrectionReason, setPostedCorrectionReason] = useState("");
  const [postedPriceDrafts, setPostedPriceDrafts] = useState<Record<number, string>>({});
  const [postedPriceReason, setPostedPriceReason] = useState("");
  const [postedPriceRequestKey, setPostedPriceRequestKey] = useState(() => `price-${crypto.randomUUID()}`);
  const [postedPieceAdds, setPostedPieceAdds] = useState<Record<number, PostedPieceAddDraft[]>>({});
  const [postedPieceDeletes, setPostedPieceDeletes] = useState<Record<number, number[]>>({});
  const [postedPieceSetReason, setPostedPieceSetReason] = useState("");
  const [postedCustomerSources, setPostedCustomerSources] = useState<CustomerReturnSource[]>([]);
  const nextManualRowId = useRef(1);
  const [manualLines, setManualLines] = useState<ManualReturnLine[]>([{ rowId: 0, invoiceGroup: 0, item_id: "", quantity: "1", unit_price: "0", unit_cost: "" }]);
  const [invoices, setInvoices] = useState<Invoice[]>([]);
  const [invoice, setInvoice] = useState<Invoice | null>(null);
  const [invoiceIds, setInvoiceIds] = useState<number[]>([]);
  const selectedInvoices = invoices.filter(x => invoiceIds.includes(x.id));
  const [warehouseId, setWarehouseId] = useState("");
  const [customerSources, setCustomerSources] = useState<CustomerReturnSource[]>([]);
  const [selectedSources, setSelectedSources] = useState<Record<number,string>>({});
  const selectedSupplierId = returnType === "purchase" ? (sourceMode === "invoice" ? invoice?.party_id : manualPartyId) : undefined;
  useEffect(() => {
    setPostedPieceAdds({});
    setPostedPieceDeletes({});
    setPostedPieceSetReason("");
  }, [selected?.id]);

  useEffect(() => { let active = true; setSelectedSources({}); setCustomerSources([]); if (returnType === "purchase" && warehouseId && selectedSupplierId) { void api<typeof customerSources>(`/api/lookups/?kind=customer-return-stock&warehouse_id=${warehouseId}&supplier_id=${selectedSupplierId}`).then(rows => { if (active) setCustomerSources(rows); }).catch(() => { if (active) setCustomerSources([]); }); } return () => { active = false; }; }, [returnType, warehouseId, selectedSupplierId]);
  useEffect(() => {
    let active = true;
    setPostedCustomerSources([]);
    if (selected?.status === "posted" && selected.return_type === "purchase" && selected.warehouse_id && selected.supplier_id) {
      void api<CustomerReturnSource[]>(`/api/lookups/?kind=customer-return-stock&warehouse_id=${selected.warehouse_id}&supplier_id=${selected.supplier_id}`)
        .then(rows => { if (active) setPostedCustomerSources(rows); })
        .catch(() => { if (active) setPostedCustomerSources([]); });
    }
    return () => { active = false; };
  }, [selected?.id, selected?.status, selected?.warehouse_id, selected?.supplier_id]);
  const sourceSelect = (itemId:number) => returnType === "purchase" ? <select aria-label="مصدر مرتجع العميل" value={selectedSources[itemId] || ""} onChange={e=>{const value=e.target.value;setSelectedSources(p=>({...p,[itemId]:value}));setPieceInputs(p=>Object.fromEntries(Object.entries(p).map(([key,rows])=>[key,rows?.map(piece=>({...piece,source_customer_piece_id:undefined}))])));}}><option value="">اختر مرتجع العميل المصدر</option>{customerSources.filter(x=>x.item_id===itemId).map(x=><option key={x.id} value={x.id}>{x.return_no} · متاح {x.available_quantity} · أكواد مؤهلة: {x.eligible_piece_codes.join("، ")}</option>)}</select> : null;
  const [quantities, setQuantities] = useState<Record<number, string>>({});
  const [inspection, setInspection] = useState<Record<number, { accepted: string; rejected: string; reason: string }>>({});
  const [pieceInspection, setPieceInspection] = useState<Record<number, { inspection_status: string; rejection_reason: string }>>({});
  const [piecePreviews, setPiecePreviews] = useState<Record<number,{manual:boolean;amount:string|null;months:number}>>({});
  const previewBasisKey = JSON.stringify(selected?.lines.flatMap(line => (line.pieces || []).map(piece => [piece.id, pieceManualInputs[piece.id]?.date_basis || piece.consumption_date_basis || "invoice"])) || []);
  useEffect(() => {
    let active = true;
    setPiecePreviews({});
    if (!selected || selected.status !== "inspecting" || selected.return_type !== "sales" || !consumptionCalculationDate) return () => { active = false; };
    const bases = new Map<number, string>(JSON.parse(previewBasisKey));
    const pieces = selected.lines.flatMap(line => line.pieces || []).filter(piece => piece.inspection_status === "accepted");
    void Promise.all(pieces.map(async piece => {
      try {
        const result = await api<{manual:boolean;amount:string|null;months:number}>(`/api/returns/${selected.id}/`, {method:"POST",body:JSON.stringify({piece_id:piece.id,date_basis:bases.get(piece.id),calculation_date:consumptionCalculationDate})});
        return [piece.id,result] as const;
      } catch { return null; }
    })).then(results => { if (active) setPiecePreviews(Object.fromEntries(results.filter((result): result is NonNullable<typeof result> => result !== null))); });
    return () => { active = false; };
  }, [selected, consumptionCalculationDate, previewBasisKey]);

  const [pieceEditDrafts, setPieceEditDrafts] = useState<Record<number, { piece_code: string; production_date: string; supplier_id: string }>>({});
  const [lineEditDrafts, setLineEditDrafts] = useState<Record<number, { item_id: string; original_unit_price: string; original_unit_cost: string }>>({});
  const [stockRows, setStockRows] = useState<StockRow[]>([]);
  const [stockMovements, setStockMovements] = useState<StockMovementRow[]>([]);
  const [stockSearch, setStockSearch] = useState("");
  const [returnSearch, setReturnSearch] = useState("");
  const [reportSearch, setReportSearch] = useState("");
  const [stockBranchId, setStockBranchId] = useState("");
  const [reportBranchId, setReportBranchId] = useState("");
  const [reportType, setReportType] = useState("");
  const [reportStatus, setReportStatus] = useState("");
  const [reportFrom, setReportFrom] = useState(monthStartDate());
  const [reportTo, setReportTo] = useState(localDate());
  const [reportSummary, setReportSummary] = useState<ReportSummary | null>(null);
  const [reportRows, setReportRows] = useState<ReportRow[]>([]);
  const [loadedReportKey, setLoadedReportKey] = useState("");
  const reportRequest = useRef(0);
  const reportKey = JSON.stringify([reportFrom, reportTo, reportBranchId, reportType, reportStatus]);
  const reportCurrent = loadedReportKey === reportKey && reportFrom <= reportTo;

  const loadDashboard = useCallback(async () => {
    const data = await api<Summary>("/api/dashboard/");
    setSummary(data);
  }, []);
  const loadReturns = useCallback(async () => {
    const data = await api<ReturnRow[]>("/api/returns/");
    setReturns(data);
  }, []);
  const refresh = useCallback(async () => {
    setError("");
    const safe = (work: Promise<unknown>) => work.catch(() => undefined);
    await Promise.all([
      hasPermission("view_returnheader") ? safe(loadDashboard()) : Promise.resolve(),
      hasPermission("view_returnheader") ? safe(loadReturns()) : Promise.resolve(),
      hasPermission("view_branch") ? safe(api<Branch[]>("/api/lookups/?kind=branches").then(setBranches)) : Promise.resolve(),
      hasPermission("view_warehouse") ? safe(api<Warehouse[]>("/api/lookups/?kind=warehouses").then(setWarehouses)) : Promise.resolve(),
      hasPermission("view_customer") ? safe(api<Customer[]>("/api/lookups/?kind=customers").then(setCustomers)) : Promise.resolve(),
      hasPermission("view_supplier") ? safe(api<Supplier[]>("/api/lookups/?kind=suppliers").then(setSuppliers)) : Promise.resolve(),
      hasPermission("view_item") ? safe(api<Item[]>("/api/lookups/?kind=items").then(setItems)) : Promise.resolve(),
      hasPermission("view_itemconsumptionrule") ? safe(api<Policy[]>("/api/consumption-policies/").then(setPolicies)) : Promise.resolve(),
    ]);
  }, [loadDashboard, loadReturns, permissions, isSuperuser]);
  const loadStock = useCallback(async () => {
    const query = new URLSearchParams();
    if (stockBranchId) query.set("branch_id", stockBranchId);
    const queryString = query.toString();
    const suffix = queryString ? `?${queryString}` : "";
    const [balances, movements] = await Promise.all([
      api<StockRow[]>(`/api/stock/${suffix}`),
      api<StockMovementRow[]>(`/api/stock/movements/${suffix}`),
    ]);
    setStockRows(balances);
    setStockMovements(movements);
  }, [stockBranchId]);

  const loadReports = useCallback(async () => {
    if (reportFrom > reportTo) return;
    const key = JSON.stringify([reportFrom, reportTo, reportBranchId, reportType, reportStatus]);
    const request = ++reportRequest.current;
    setLoadedReportKey("");
    const query = new URLSearchParams({ date_from: reportFrom, date_to: reportTo });
    if (reportBranchId) query.set("branch_id", reportBranchId);
    if (reportType) query.set("return_type", reportType);
    if (reportStatus) query.set("status", reportStatus);
    const data = await api<{ summary: ReportSummary; rows: ReportRow[] }>(`/api/reports/returns/?${query.toString()}`);
    if (request !== reportRequest.current) return;
    setReportSummary(data.summary);
    setReportRows(data.rows);
    setLoadedReportKey(key);
  }, [reportFrom, reportTo, reportBranchId, reportType, reportStatus]);

  useEffect(() => { void refresh(); }, [refresh]);
  useEffect(() => {
    if (tab === "stock") {
      void loadStock().catch(e => setError(e instanceof Error ? e.message : "تعذر تحميل بيانات المخزون."));
    } else if (tab === "reports") {
      void loadReports().catch(e => setError(e instanceof Error ? e.message : "تعذر تحميل التقارير."));
    }
  }, [tab, loadStock, loadReports]);

  const openReturn = async (id: number) => {
    setError("");
    try {
      const data = await api<ReturnDetail>(`/api/returns/${id}/`);
      setSelected(data);
      setReversalReason("");
      setAdminNotes(data.notes || "");
      setAdminNotesReason("");
      setAdminReferences(Object.fromEntries(data.lines.filter(line => !line.source_invoice_id && line.external_invoice_no).map(line => [`${line.external_invoice_no}|${line.original_invoice_date}`, {oldNo: line.external_invoice_no!, date: line.original_invoice_date!, value: line.external_invoice_no!, reason: ""}])));
      const initialManual: Record<number, { amount: string; reason: string }> = {};
      const initialInspection: Record<number, { accepted: string; rejected: string; reason: string }> = {};
      data.lines.forEach(line => {
        initialManual[line.id] = { amount: "", reason: "" };
        initialInspection[line.id] = { accepted: line.accepted_quantity, rejected: line.rejected_quantity, reason: line.rejection_reason || "" };
      });
      setManualInputs(initialManual); setPieceManualInputs({});
      setInspection(initialInspection);
      setPieceInspection(Object.fromEntries(data.lines.flatMap(line => (line.pieces || []).map(piece => [piece.id, { inspection_status: piece.inspection_status, rejection_reason: piece.rejection_reason || "" }]))));
    } catch (e) { setError(e instanceof Error ? e.message : "تعذر فتح المرتجع."); }
  };

  const loadInvoices = useCallback(async () => {
    setBusy(true);
    try {
      const data = await api<Invoice[]>(`/api/invoices/?type=${returnType}`);
      setInvoices(data);
      setInvoice(null);
      setInvoiceIds([]);
      setQuantities({});
    } catch (e) {
      setError(e instanceof Error ? e.message : "تعذر تحميل الفواتير السابقة.");
    } finally {
      setBusy(false);
    }
  }, [returnType]);

  useEffect(() => {
    if (newOpen && sourceMode === "invoice") void loadInvoices();
  }, [newOpen, sourceMode, loadInvoices]);

  const createReturn = async () => {
    if (!warehouseId) { setError("اختر المخزن قبل استلام طلب المرتجع."); return; }
    let payload: Record<string, unknown>;
    if (sourceMode === "invoice") {
      if (!selectedInvoices.length) { setError("اختر فاتورة واحدة على الأقل."); return; }
      const lines = selectedInvoices.flatMap(inv => inv.lines).filter(x => Number(quantities[x.source_line_id] || 0) > 0)
        .map(x => ({ source_line_id: x.source_line_id, requested_quantity: quantities[x.source_line_id], source_customer_return_line_id: selectedSources[x.item_id] || null }));
      const externalLines = manualLines.filter(x=>x.item_id && Number(x.quantity)>0);
      if (externalLines.some(x=>!x.external_invoice_no?.trim() || !x.original_invoice_date || !x.unit_price.trim() || !x.unit_cost)) { setError("أكمل بيانات الفاتورة الخارجية والصنف والسعر والتكلفة."); return; }
      lines.push(...externalLines.map(x=>({item_id:Number(x.item_id),requested_quantity:x.quantity,unit_price:x.unit_price,unit_cost:x.unit_cost,external_invoice_no:x.external_invoice_no,original_invoice_date:x.original_invoice_date,source_customer_return_line_id:null,manual_index:x.rowId} as any)));
      if (!lines.length) { setError("حدد كمية مرتجع لصنف واحد على الأقل."); return; }
      payload = {
        return_type: returnType, invoice_id: selectedInvoices[0].id, invoice_ids: selectedInvoices.map(x=>x.id), request_date: localDate(),
        branch_id: selectedInvoices[0].branch_id, warehouse_id: warehouseId, lines
      };
    } else {
      if (!manualPartyId || !manualBranchId || (sourceMode === "none" && !manualInvoiceDate) || (sourceMode === "none" && !manualReason.trim()) || (sourceMode === "external" && manualLines.some(x => x.item_id && (!x.external_invoice_no?.trim() || !x.original_invoice_date)))) {
        setError(sourceMode === "external" ? "أكمل العميل/المورد والفرع وتاريخ الفاتورة ورقم الفاتورة الخارجية." : "أكمل العميل/المورد والفرع وتاريخ الفاتورة وسبب عدم وجودها."); return;
      }
      const lines = manualLines.map((x,index) => ({...x,index})).filter(x => x.item_id && Number(x.quantity) > 0).map(x => ({
        manual_index: x.rowId, external_invoice_no: sourceMode === "external" ? x.external_invoice_no : undefined, original_invoice_date: sourceMode === "external" ? x.original_invoice_date : manualInvoiceDate,
        item_id: Number(x.item_id), requested_quantity: x.quantity,
        unit_price: x.unit_price, unit_cost: x.unit_cost || null, source_customer_return_line_id: selectedSources[Number(x.item_id)] || null
      }));
      if (!lines.length) { setError("أضف صنفًا واحدًا على الأقل وحدد الكمية."); return; }
      if (lines.some(x => !x.unit_price.trim() || !Number.isFinite(Number(x.unit_price)) || Number(x.unit_price) < 0)) {
        setError("أدخل سعر الوحدة لكل صنف؛ يمكن إدخال صفر صراحةً."); return;
      }
      if (returnType === "sales" && lines.some(x => !x.unit_cost || Number(x.unit_cost) < 0)) {
        setError("في مرتجع المبيعات بدون فاتورة، أدخل تكلفة المخزون لكل صنف."); return;
      }
      payload = {
        return_type: returnType, request_date: localDate(), branch_id: Number(manualBranchId),
        warehouse_id: warehouseId, customer_id: returnType === "sales" ? Number(manualPartyId) : undefined,
        supplier_id: returnType === "purchase" ? Number(manualPartyId) : undefined,
        original_invoice_date: sourceMode === "none" ? manualInvoiceDate : undefined,
        external_invoice_no: sourceMode === "none" ? manualInvoiceNo : undefined,
        no_invoice_reason: sourceMode === "none" ? manualReason : "فاتورة خارجية غير مسجلة داخل النظام", lines
      };
    }
    if (returnType === "purchase" && (payload.lines as {source_customer_return_line_id?: string | null}[]).some(line => !line.source_customer_return_line_id)) { setError("اختر مصدر مرتجع العميل لكل صنف؛ لا يمكن إرجاع بضاعة عامة للمورد."); return; }
    if (returnType === "purchase") {
      const totals = new Map<number, number>();
      for (const line of payload.lines as {source_customer_return_line_id: string; requested_quantity: string}[]) {
        const id = Number(line.source_customer_return_line_id);
        totals.set(id, (totals.get(id) || 0) + Number(line.requested_quantity));
      }
      for (const [id, quantity] of totals) {
        const source = customerSources.find(x=>x.id===id);
        if (!source || quantity > Number(source.available_quantity)) { setError("الكمية المطلوبة أكبر من المتاح من مرتجع العميل المحدد."); return; }
      }
    }
    for (const line of (payload.lines as {item_id?: number; source_line_id?: number; requested_quantity: string; pieces?: PieceInput[]}[])) {
      const itemId = line.item_id || selectedInvoices.flatMap(x=>x.lines).find(x => x.source_line_id === line.source_line_id)?.item_id;
      const item = items.find(x => x.id === itemId);
      const key = line.source_line_id ? "invoice:" + line.source_line_id : "manual:" + (line as {manual_index?: number}).manual_index;
      const pieces = pieceInputs[key];
      if (!Number.isInteger(Number(line.requested_quantity))) { setError("الكمية يجب أن تكون عدد قطع صحيحًا."); return; }
      if (pieces !== undefined) {
        if (!Number.isInteger(Number(line.requested_quantity)) || pieces.length !== Number(line.requested_quantity)) { setError("راجع عدد القطع وتواريخ الإنتاج للصنف " + item?.name); return; }
        if (returnType === "purchase" && pieces.some(p=>!p.source_customer_piece_id)) { setError("اختر قطعة مرتجع العميل الأصلية لكل قطعة مرتجعة للمورد."); return; }
      line.pieces = pieces.map(piece => ({...piece, supplier_id: piece.supplier_id || (returnType === "sales" && item?.supplier_ids?.length === 1 ? String(item.supplier_ids[0]) : "")}));
      } else { line.pieces = Array.from({length:Number(line.requested_quantity)},()=>({piece_code:"",production_date:"",supplier_id:returnType === "sales" && item?.supplier_ids?.length === 1 ? String(item.supplier_ids[0]) : ""})); }
    }
    if (returnType === "purchase") {
      const ids = (payload.lines as {pieces:PieceInput[]}[]).flatMap(line=>line.pieces.map(p=>p.source_customer_piece_id));
      if (new Set(ids).size !== ids.length) { setError("لا يمكن اختيار قطعة العميل الأصلية أكثر من مرة."); return; }
    }
    setBusy(true); setError("");
    try {
      const created = await api<ReturnDetail>("/api/returns/", { method: "POST", body: JSON.stringify(payload) });
      setNewOpen(false); setInvoice(null); setInvoices([]); setWarehouseId(""); setPieceInputs({});
      setManualPartyId(""); setManualReason(""); setManualInvoiceNo("");
      nextManualRowId.current = 1;
      setManualLines([{ rowId: 0, invoiceGroup: 0, item_id: "", quantity: "1", unit_price: "0", unit_cost: "" }]);
      await refresh(); await openReturn(created.id);
    } catch (e) { setError(e instanceof Error ? e.message : "تعذر إنشاء طلب المرتجع."); }
    finally { setBusy(false); }
  };

  const action = async (name: string, body: unknown = {}) => {
    if (!selected) return;
    setBusy(true); setError("");
    try {
      await api(`/api/returns/${selected.id}/${name}/`, { method: "POST", body: JSON.stringify(body) });
      if (name === "inspect") {
        const updated = await api<ReturnDetail>(`/api/returns/${selected.id}/`);
        setSelected(updated);
      } else {
        await openReturn(selected.id);
      }
      await refresh();
      return true;
    } catch (e) { setError(e instanceof Error ? e.message : "تعذر تنفيذ الإجراء."); return false; }
    finally { setBusy(false); }
  };

  const editReturn = async (body: unknown): Promise<boolean> => {
    if (!selected) return false;
    setBusy(true); setError("");
    try {
      await api(`/api/returns/${selected.id}/`, { method: "PATCH", body: JSON.stringify(body) });
      await openReturn(selected.id); await refresh();
      return true;
    } catch (e) { setError(e instanceof Error ? e.message : "تعذر تعديل أمر المرتجع."); return false; }
    finally { setBusy(false); }
  };

  const isReturnLineEditable = (line: ReturnLine) =>
    !Number(line.accepted_quantity) && !Number(line.rejected_quantity) &&
    !line.pieces?.some(piece => piece.inspection_status !== "pending");

  const savePostedPriceCorrections = async () => {
    if (!selected || busy || !postedPriceReason.trim()) return;
    const changes: Record<string, {original_unit_price: string}> = {};
    for (const line of selected.lines) {
      const price = postedPriceDrafts[line.id];
      if (price === undefined || !price.trim()) continue;
      if (!Number.isFinite(Number(price)) || Number(price) < 0) { setError("أدخل سعرًا صالحًا غير سالب."); return; }
      if (Number(price) !== Number(line.original_unit_price)) changes[String(line.id)] = {original_unit_price: price};
    }
    if (!Object.keys(changes).length) return;
    const saved = await action("correct", {changes, reason: postedPriceReason.trim(), request_key: postedPriceRequestKey});
    if (!saved) return;
    setPostedPriceDrafts({});
    setPostedPriceReason("");
    setPostedPriceRequestKey(`price-${crypto.randomUUID()}`);
  };

  const savePostedPieceCorrections = async () => {
    if (!selected || !postedCorrectionReason.trim()) return;
    const changes: Record<string, unknown> = {};
    for (const line of selected.lines) {
      const pieces = line.pieces || [];
      const edited = pieces.filter(piece => postedPieceDrafts[piece.id]);
      if (!edited.length) continue;
      const next = pieces.map(piece => ({...piece, ...(postedPieceDrafts[piece.id] || {})}));
      const accepted = next.filter(piece => piece.inspection_status === "accepted").length;
      const rejected = next.filter(piece => piece.inspection_status === "rejected").length;
      const rejectionReason = next.filter(piece => piece.inspection_status === "rejected")
        .map(piece => piece.rejection_reason?.trim()).filter(Boolean).join("؛ ");
      changes[String(line.id)] = {
        accepted_quantity: accepted.toFixed(3),
        rejected_quantity: rejected.toFixed(3),
        original_unit_price: line.original_unit_price,
        rejection_reason: rejectionReason,
        pieces: edited.map(piece => {
          const draft = postedPieceDrafts[piece.id]!;
          return {
            id: piece.id,
            status: draft.inspection_status,
            reason: draft.inspection_status === "rejected" ? draft.rejection_reason.trim() : "",
            piece_code: draft.piece_code.trim(),
            production_date: draft.production_date || null,
            ...(draft.manual_consumption_amount.trim() || draft.manual_reason.trim()
              ? {manual_consumption_amount: draft.manual_consumption_amount, manual_reason: draft.manual_reason}
              : {}),
          };
        }),
      };
    }
    if (!Object.keys(changes).length) return;
    const saved = await action("correct", {
      changes, reason: postedCorrectionReason.trim(),
      request_key: `ui-${crypto.randomUUID()}`,
    });
    if (!saved) return;
    setPostedPieceDrafts({});
    setPostedCorrectionReason("");
  };

  const savePostedPieceSetChanges = async () => {
    if (!selected || !postedPieceSetReason.trim()) return;
    const changes: Record<string, unknown> = {};
    for (const line of selected.lines) {
      const additions = postedPieceAdds[line.id] || [];
      const deletions = postedPieceDeletes[line.id] || [];
      if (!additions.length && !deletions.length) continue;
      const add_pieces = additions.map(draft => ({
        status: draft.status,
        reason: draft.status === "rejected" ? draft.reason.trim() : "",
        production_date: draft.production_date || null,
        consumption_date_basis: draft.consumption_date_basis,
        ...(draft.manual_consumption_amount.trim() || draft.manual_reason.trim()
          ? {manual_consumption_amount: draft.manual_consumption_amount, manual_reason: draft.manual_reason}
          : {}),
        ...(selected.return_type === "purchase"
          ? {source_customer_piece_id: Number(draft.source_customer_piece_id), supplier_id: selected.supplier_id}
          : (draft.supplier_id ? {supplier_id: Number(draft.supplier_id)} : {})),
      }));
      changes[String(line.id)] = {
        add_pieces, delete_piece_ids: deletions,
        original_unit_price: line.original_unit_price,
      };
    }
    if (!Object.keys(changes).length) return;
    if (selected.return_type === "purchase" && Object.values(postedPieceAdds).flat().some(x => !x.source_customer_piece_id.trim())) {
      setError("اختر قطعة العميل المصدر لكل قطعة جديدة في مرتجع المورد.");
      return;
    }
    setBusy(true); setError("");
    try {
      await api(`/api/returns/${selected.id}/correct/`, {
        method: "POST",
        body: JSON.stringify({
          changes, reason: postedPieceSetReason.trim(),
          request_key: `ui-piece-set-${crypto.randomUUID()}`,
        }),
      });
      setPostedPieceAdds({});
      setPostedPieceDeletes({});
      setPostedPieceSetReason("");
      await openReturn(selected.id);
      await refresh();
    } catch (e) {
      setError(e instanceof Error ? e.message : "تعذر إضافة أو حذف القطع.");
    } finally {
      setBusy(false);
    }
  };

  const savePieceDetails = async (line: ReturnLine, piece: NonNullable<ReturnLine["pieces"]>[number]) => {
    const draft = pieceEditDrafts[piece.id] || {
      piece_code: piece.piece_code,
      production_date: piece.production_date || "",
      supplier_id: piece.supplier_id ? String(piece.supplier_id) : "",
    };
    if (await editReturn({
      action: "update_piece", line_id: line.id, piece_id: piece.id,
      piece_code: draft.piece_code, production_date: draft.production_date,
      supplier_id: draft.supplier_id || null,
    })) setPieceEditDrafts(current => { const next = {...current}; delete next[piece.id]; return next; });
  };

  const saveExternalLine = async (line: ReturnLine) => {
    const draft = lineEditDrafts[line.id] || {
      item_id: String(line.item_id),
      original_unit_price: line.original_unit_price,
      original_unit_cost: line.original_unit_cost || "",
    };
    if (await editReturn({
      action: "update_external_line", line_id: line.id, item_id: Number(draft.item_id),
      original_unit_price: draft.original_unit_price, original_unit_cost: draft.original_unit_cost || null,
    })) setLineEditDrafts(current => { const next = {...current}; delete next[line.id]; return next; });
  };

  const removeReturnLine = (line: ReturnLine) => {
    if (!window.confirm(`هل تريد حذف الصنف "${line.item_name}" من أمر المرتجع؟`)) return;
    void editReturn({ action: "remove_line", line_id: line.id });
  };

  const changeReturnQuantity = (line: ReturnLine) => {
    const value = window.prompt("أدخل الكمية الجديدة (عدد صحيح):", line.requested_quantity);
    if (value === null || !value.trim()) return;
    void editReturn({ action: "update_quantity", line_id: line.id, requested_quantity: value.trim() });
  };

  const removeReturnInvoice = (invoiceId: number, invoiceNo: string) => {
    if (!window.confirm(`سيتم حذف كل أصناف الفاتورة "${invoiceNo}" من أمر المرتجع. هل تريد المتابعة؟`)) return;
    void editReturn({ action: "remove_invoice", invoice_id: invoiceId });
  };

  const removeExternalReturnInvoice = (invoiceNo: string, invoiceDate: string) => {
    if (!window.confirm(`سيتم حذف كل أصناف الفاتورة الخارجية "${invoiceNo}" من أمر المرتجع. هل تريد المتابعة؟`)) return;
    void editReturn({ action: "remove_invoice", external_invoice_no: invoiceNo, original_invoice_date: invoiceDate });
  };

  const editExternalReturnInvoice = (invoiceNo: string, invoiceDate: string) => {
    const nextNo = window.prompt("رقم الفاتورة الخارجية الجديد:", invoiceNo);
    if (nextNo === null || !nextNo.trim()) return;
    const nextDate = window.prompt("تاريخ الفاتورة الجديد (YYYY-MM-DD):", invoiceDate);
    if (nextDate === null || !nextDate.trim()) return;
    void editReturn({
      action: "update_external_invoice",
      old_external_invoice_no: invoiceNo,
      old_original_invoice_date: invoiceDate,
      external_invoice_no: nextNo.trim(),
      original_invoice_date: nextDate.trim(),
    });
  };

  const editPolicy = (policy: Policy) => {
    setPolicyItemId(String(policy.item_id));
    setPolicyEditId(policy.id);
    setPolicyEffectiveFrom(policy.effective_from);
    setPolicyEffectiveTo(policy.effective_to || "");
    setPolicyTiers(Array.from({ length: 12 }, (_, i) => policy.tiers.find(t => t.month_number === i + 1) || { month_number: i + 1, value_type: "percent" as const, value: "0" }));
  };
  const selectPolicyItem = (id: string) => {
    setPolicyItemId(id); setPolicyEditId(null); setPolicyEffectiveFrom(""); setPolicyEffectiveTo("");
    setPolicyTiers(Array.from({ length: 12 }, (_, i) => ({ month_number: i + 1, value_type: "percent" as const, value: "0" })));
  };
  const savePolicy = async () => {
    if (!policyItemId || !policyEffectiveFrom) { setError("اختر الصنف وتاريخ البداية."); return; }
    if (policyEffectiveTo && policyEffectiveTo < policyEffectiveFrom) { setError("تاريخ النهاية قبل تاريخ البداية."); return; }
    setBusy(true); setError(""); setNotice("");
    try {
      await api("/api/consumption-policies/", { method: "POST", body: JSON.stringify({
        item_id: Number(policyItemId), policy_id: policyEditId, effective_from: policyEffectiveFrom, effective_to: policyEffectiveTo || null, tiers: policyTiers
      }) });
      const updated = await api<Policy[]>("/api/consumption-policies/");
      setPolicies(updated); selectPolicyItem(policyItemId);
      setNotice("تم حفظ السياسة وتسجيل تاريخ ووقت التعديل.");
    } catch (e) { setError(e instanceof Error ? e.message : "تعذر حفظ سياسة الاستهلاك."); }
    finally { setBusy(false); }
  };

  const loadCustomerCredit = async (id: string) => {
    setCreditCustomerId(id); setCreditBalance(null); setCreditOpeningBalance(null); setCreditTransactions([]);
    setCustomerFinancialAccountId("");
    if (!id) return;
    try {
      const [result, accounts] = await Promise.all([
        api<{ available_credit: string; opening_balance: string; transactions: CustomerCreditMovement[] }>(`/api/customers/${id}/credit/`),
        api<FinancialAccountOption[]>("/api/financial-accounts/"),
      ]);
      setCreditBalance(result.available_credit);
      setCreditOpeningBalance(result.opening_balance);
      setCreditTransactions(result.transactions || []);
      setCustomerFinancialAccounts(accounts.filter(account => account.is_active && account.currency_code === "EGP"));
    } catch (e) { setError(e instanceof Error ? e.message : "تعذر تحميل كشف حساب العميل والحسابات المالية."); }
  };

  const submitCredit = async (operation: "use" | "refund") => {
    if (!creditCustomerId || !creditAmount.trim()) { setError("اختر العميل وأدخل المبلغ."); return; }
    if (operation === "refund" && !customerFinancialAccountId) { setError("اختر الخزينة أو البنك الذي سيُصرف منه الاسترداد."); return; }
    if (operation === "refund" && !["cash", "bank", "bank_transfer", "cheque"].includes(paymentMethod)) { setError("طريقة صرف الاسترداد يجب أن تكون نقدي أو تحويل بنكي أو شيك."); return; }
    setBusy(true); setError(""); setNotice("");
    const keyScope = `customer:${operation}:${creditCustomerId}`;
    const key = customerActionKey?.startsWith(`${keyScope}:`) ? customerActionKey : `${keyScope}:${newIdempotencyToken()}`;
    setCustomerActionKey(key);
    const body = operation === "use"
      ? { operation, amount: creditAmount, document_reference: creditReference, idempotency_key: key }
      : { operation, amount: creditAmount, payment_method: paymentMethod, financial_account_id: Number(customerFinancialAccountId), idempotency_key: key };
    try {
      const actionResult = await api<{ refund_no?: string }>(`/api/customers/${creditCustomerId}/credit/`, { method: "POST", body: JSON.stringify(body) });
      const result = await api<{ available_credit: string; opening_balance: string; transactions: CustomerCreditMovement[] }>(`/api/customers/${creditCustomerId}/credit/`);
      setCreditBalance(result.available_credit);
      setCreditOpeningBalance(result.opening_balance);
      setCreditTransactions(result.transactions || []);
      if (operation === "refund") {
        const accounts = await api<FinancialAccountOption[]>("/api/financial-accounts/");
        setCustomerFinancialAccounts(accounts.filter(account => account.is_active && account.currency_code === "EGP"));
        setCustomerFinancialAccountId("");
      }
      setCreditAmount(""); setCustomerActionKey(null);
      setNotice(operation === "use" ? "تم تسجيل استخدام الرصيد." : `تم تسجيل الاسترداد النقدي من الحساب المالي المحدد. رقم الإيصال: ${actionResult.refund_no || "—"}`);
      await refresh();
    } catch (e) { setError(e instanceof Error ? e.message : "تعذر تنفيذ تسوية الرصيد."); }
    finally { setBusy(false); }
  };


  const loadSupplierCredit = async (id: string) => {
    setCreditSupplierId(id); setSupplierCreditBalance(null);
    if (!id) return;
    try {
      const [result, accounts] = await Promise.all([
        api<{ available_credit: string }>(`/api/suppliers/${id}/credit/`),
        api<FinancialAccountOption[]>("/api/financial-accounts/"),
      ]);
      setSupplierCreditBalance(result.available_credit);
      setSupplierFinancialAccounts(accounts.filter(account => account.is_active && account.currency_code === "EGP"));
      setSupplierFinancialAccountId("");
    } catch (e) { setError(e instanceof Error ? e.message : "تعذر تحميل رصيد المورد والحسابات المالية."); }
  };

  const submitSupplierCredit = async (operation: "use" | "refund") => {
    if (!creditSupplierId || !creditAmount.trim()) { setError("اختر المورد وأدخل المبلغ."); return; }
    if (operation === "use" && !creditReference.trim()) { setError("أدخل مرجع تسوية المورد."); return; }

    setBusy(true); setError(""); setNotice("");
    const keyScope = `supplier:${operation}:${creditSupplierId}`;
    const key = supplierActionKey?.startsWith(`${keyScope}:`) ? supplierActionKey : `${keyScope}:${newIdempotencyToken()}`;
    setSupplierActionKey(key);
    const body = operation === "use"
      ? { operation, amount: creditAmount, document_reference: creditReference, idempotency_key: key }
      : { operation, amount: creditAmount, payment_method: paymentMethod, idempotency_key: key };
    try {
      const actionResult = await api<{ refund_no?: string }>(`/api/suppliers/${creditSupplierId}/credit/`, { method: "POST", body: JSON.stringify(body) });
      const result = await api<{ available_credit: string }>(`/api/suppliers/${creditSupplierId}/credit/`);
      setSupplierCreditBalance(result.available_credit); setCreditAmount(""); setSupplierActionKey(null);
      setNotice(operation === "use" ? "تم تسجيل تسوية رصيد المورد." : `تم تسجيل استرداد المورد نقديًا. رقم الإيصال: ${actionResult.refund_no || "—"}`);
      await refresh();
    } catch (e) { setError(e instanceof Error ? e.message : "تعذر تنفيذ تسوية رصيد المورد."); }
    finally { setBusy(false); }
  };

  const submitSupplierCombined = async () => {
    if (!creditSupplierId || !creditReference.trim() || (!creditAmount.trim() && !supplierGoodsItemId)) {
      setError("اختر المورد وأدخل مرجع التسوية ومبلغًا نقديًا أو بضاعة بديلة."); return;
    }
    if (supplierGoodsItemId && (!supplierGoodsWarehouseId || !supplierGoodsQuantity.trim() || !supplierGoodsUnitCost.trim())) {
      setError("أكمل المخزن والكمية وتكلفة البضاعة البديلة."); return;
    }
    if (Number(creditAmount || 0) > 0 && !["cash", "bank", "bank_transfer", "cheque"].includes(paymentMethod)) {
      setError("اختر نقدي أو تحويل بنكي أو شيك لاستلام المبلغ النقدي."); return;
    }
    if (Number(creditAmount || 0) > 0 && !supplierFinancialAccountId) {
      setError("اختر حساب الخزينة أو البنك الذي سيستقبل النقدية."); return;
    }
    setBusy(true); setError(""); setNotice("");
    const scope = `supplier:combined:${creditSupplierId}`;
    const key = supplierActionKey?.startsWith(`${scope}:`) ? supplierActionKey : `${scope}:${newIdempotencyToken()}`;
    setSupplierActionKey(key);
    const goods_lines = supplierGoodsItemId ? [{
      item_id: Number(supplierGoodsItemId), warehouse_id: Number(supplierGoodsWarehouseId),
      quantity: supplierGoodsQuantity, unit_cost: supplierGoodsUnitCost,
    }] : [];
    try {
      const result = await api<{ goods_amount: string; cash_amount: string; remaining_credit: string }>(
        `/api/suppliers/${creditSupplierId}/credit/`,
        { method: "POST", body: JSON.stringify({
          operation: "receive_settlement", cash_amount: creditAmount || "0",
          payment_method: Number(creditAmount || 0) > 0 ? paymentMethod : "",
          financial_account_id: Number(creditAmount || 0) > 0 ? Number(supplierFinancialAccountId) : null,
          document_reference: creditReference.trim(),
          goods_lines, idempotency_key: key,
        }) }
      );
      setSupplierCreditBalance(result.remaining_credit);
      setCreditAmount(""); setSupplierGoodsItemId(""); setSupplierGoodsWarehouseId("");
      setSupplierGoodsQuantity(""); setSupplierGoodsUnitCost(""); setSupplierActionKey(null);
      setNotice(`تم استلام بضاعة بقيمة ${money(result.goods_amount)} ونقدية بقيمة ${money(result.cash_amount)}. الرصيد المتبقي: ${money(result.remaining_credit)}`);
      await refresh();
    } catch (e) { setError(e instanceof Error ? e.message : "تعذر تنفيذ التسوية المجمعة."); }
    finally { setBusy(false); }
  };

  const inspectLine = async (line: ReturnLine) => {
    if (line.pieces?.length) {
      await action("inspect", { line_id: line.id, pieces: line.pieces.filter(piece => (pieceInspection[piece.id]?.inspection_status || piece.inspection_status) !== "pending").map(piece => ({ id: piece.id, ...(pieceInspection[piece.id] || { inspection_status: piece.inspection_status, rejection_reason: piece.rejection_reason || "" }) })) });
      return;
    }
    const value = inspection[line.id];
    if (!value) return;
    await action("inspect", {
      line_id: line.id, accepted_quantity: value.accepted, rejected_quantity: value.rejected,
      rejection_reason: value.reason
    });
  };

  const totalDue = useMemo(() => selected?.lines.reduce((sum, line) => sum + Number(line.calculation?.customer_due || 0), 0) || 0, [selected]);
  const filteredStockRows = useMemo(() => {
    const term = stockSearch.trim();
    if (!term) return stockRows;
    return stockRows.filter(row => matchesSearch(row, term));
  }, [stockRows, stockSearch]);
  const stockValueTotal = useMemo(
    () => filteredStockRows.reduce((sum, row) => sum + Number(row.stock_value || 0), 0),
    [filteredStockRows],
  );

  return (
    <main className="shell">
      <aside className="sidebar">
        <div className="brand"><span className="brand-mark">A</span><div><strong>AHT Trading</strong><small>Trading & Management</small></div></div>
        <nav>
          {visibleTabs.has("dashboard") && <button className={tab === "dashboard" ? "nav-active" : ""} onClick={() => { setTab("dashboard"); setSelected(null); }}>▦ لوحة التحكم</button>}
          <button
            type="button"
            className={isReturnsTab ? "nav-active" : ""}
            aria-expanded={returnsMenuOpen}
            onClick={() => setReturnsMenuOpen(open => !open)}
            style={{ display: "flex", alignItems: "center", justifyContent: "space-between", width: "100%" }}
          >
            <span>↩ إدارة المرتجعات</span><span aria-hidden="true">{returnsMenuOpen ? "▾" : "◂"}</span>
          </button>
          {returnsMenuOpen && (
            <div className="nav-submenu" style={{ marginRight: 10, paddingRight: 8, borderRight: "2px solid var(--border, #444)", display: "grid", gap: 3 }}>
              {visibleTabs.has("returns") && <button className={tab === "returns" ? "nav-active" : ""} onClick={() => { setTab("returns"); setSelected(null); }}>طلبات المرتجعات</button>}
              {visibleTabs.has("return-settlements") && <button className={tab === "return-settlements" ? "nav-active" : ""} onClick={() => { setTab("return-settlements"); setSelected(null); }}>تسوية مستحقات المرتجعات</button>}
              {visibleTabs.has("inspection") && <button className={tab === "inspection" ? "nav-active" : ""} onClick={() => { setTab("inspection"); setSelected(null); setNewOpen(false); }}>فحص المرتجعات</button>}
              {visibleTabs.has("credit") && <button className={tab === "credit" ? "nav-active" : ""} onClick={() => { setTab("credit"); setSelected(null); }}>أرصدة العملاء</button>}
              {visibleTabs.has("supplier-credit") && <button className={tab === "supplier-credit" ? "nav-active" : ""} onClick={() => { setTab("supplier-credit"); setSelected(null); }}>أرصدة الموردين</button>}
              {visibleTabs.has("settlements") && <button className={tab === "settlements" ? "nav-active" : ""} onClick={() => { setTab("settlements"); setSelected(null); }}>سندات القبض والصرف</button>}
              {visibleTabs.has("party-balances") && <button className={tab === "party-balances" ? "nav-active" : ""} onClick={() => { setTab("party-balances"); setSelected(null); }}>كشف أرصدة الفواتير</button>}
              {visibleTabs.has("reports") && <button className={tab === "reports" ? "nav-active" : ""} onClick={() => { setTab("reports"); setSelected(null); }}>التقارير</button>}
            </div>
          )}
          <div className="nav-section-label">الموارد البشرية</div>
          {visibleTabs.has("hr-employees") && <button className={tab === "hr-employees" ? "nav-active" : ""} onClick={() => { setTab("hr-employees"); setSelected(null); }}>♙ ملفات الموظفين</button>}
          {visibleTabs.has("hr-operations") && <button className={tab === "hr-operations" ? "nav-active" : ""} onClick={() => { setTab("hr-operations"); setSelected(null); }}>▤ المرتبات والسلف والإجازات</button>}
          <div className="nav-section-label">التشغيل</div>
          {visibleTabs.has("invoices") && <button className={tab === "invoices" ? "nav-active" : ""} onClick={() => { setTab("invoices"); setSelected(null); }}>▤ فواتير المبيعات والمشتريات</button>}
          {visibleTabs.has("master") && <button className={tab === "master" ? "nav-active" : ""} onClick={() => { setTab("master"); setSelected(null); }}>▦ البيانات الأساسية</button>}
          {visibleTabs.has("policies") && <button className={tab === "policies" ? "nav-active" : ""} onClick={() => { setTab("policies"); setSelected(null); }}>◇ سياسة الاستهلاك</button>}
          <div className="nav-section-label">إدارة النظام</div>
          <button className={tab === "settings" ? "nav-active" : ""} onClick={() => { setTab("settings"); setSelected(null); }}>⚙ الإعدادات</button>
          {visibleTabs.has("financial-accounts") && <button className={tab === "financial-accounts" ? "nav-active" : ""} onClick={() => { setTab("financial-accounts"); setSelected(null); }}>▣ الخزائن والبنوك</button>}
          {isSuperuser && <button className={tab === "users" ? "nav-active" : ""} onClick={() => { setTab("users"); setSelected(null); }}>♙ المستخدمون والصلاحيات</button>}
          {visibleTabs.has("network-settings") && <button className={tab === "network-settings" ? "nav-active" : ""} onClick={() => { setTab("network-settings"); setSelected(null); }}>⌁ إعدادات الشبكة</button>}
          {visibleTabs.has("stock") && <button className={tab === "stock" ? "nav-active" : ""} onClick={() => { setTab("stock"); setSelected(null); }}>▥ المخزون</button>}

        </nav>
        <div className="offline"><i /> يعمل محلياً — Offline</div>
      </aside>
      <section className="workspace">
        <header><div><span className="eyebrow">AHT TRADING</span><h1>{selected ? `المرتجع ${selected.return_no}` : tab === "returns" ? "طلبات المرتجعات" : tab === "return-settlements" ? "تسوية مستحقات المرتجعات" : tab === "invoices" ? "فواتير المبيعات والمشتريات" : tab === "inspection" ? "قائمة فحص المرتجعات" : tab === "settlements" ? "سندات القبض والصرف" : tab === "party-balances" ? "كشف أرصدة الفواتير" : tab === "supplier-credit" ? "أرصدة الموردين" : tab === "credit" ? "أرصدة العملاء" : tab === "policies" ? "سياسات الاستهلاك" : tab === "master" ? "إدارة البيانات الأساسية" : tab === "settings" ? "إعدادات النظام" : tab === "maintenance" ? "النسخ الاحتياطي والاستعادة" : tab === "financial-accounts" ? "الخزائن والحسابات البنكية" : tab === "users" ? "إدارة المستخدمين والصلاحيات" : tab === "network-settings" ? "إعدادات الشبكة" : tab === "stock" ? "استعلام المخزون" : tab === "reports" ? "تقارير المرتجعات" : tab === "hr-employees" ? "ملفات الموظفين" : "لوحة التحكم"}</h1></div><div className="header-meta"><span>العملة: EGP</span><b>مشغل النظام</b></div></header>
        {error && <div className="alert"><span>{error}</span><button onClick={() => setError("")}>إغلاق</button></div>}
        {selected ? (
          <section className="panel">
            <div className="panel-head"><div><span className="eyebrow">RETURN WORKFLOW</span><h2>{selected.return_no}</h2><p>المصدر: {new Set(selected.lines.map(x=>x.external_invoice_no).filter(Boolean)).size > 1 ? "فواتير خارجية متعددة" : selected.original_invoice_no} · تاريخ المستند: {new Set(selected.lines.map(x=>x.original_invoice_date).filter(Boolean)).size > 1 ? "تواريخ متعددة" : selected.original_invoice_date || "غير محدد"} · تاريخ الاستلام: {selected.request_date}</p>{selected.no_invoice_reason && <p className="field-hint">سبب عدم توفر الفاتورة: {selected.no_invoice_reason}</p>}</div><span className="status">{labels[selected.status] || selected.status}</span></div>
            <div className="detail-grid"><div><small>نوع المرتجع</small><b>{selected.return_type === "sales" ? "مرتجع مبيعات" : "مرتجع مشتريات"}</b></div><div><small>عدد الأصناف</small><b>{selected.lines.length}</b></div><div><small>{selected.return_type === "sales" ? "مستحق العميل" : "مستحق المورد"}</small><b>{money(totalDue)}</b></div></div>
            {["received", "inspecting"].includes(selected.status) && hasPermission("change_returnheader") && (
              <div className="panel-head">
                <div><h3>تعديل الفواتير والأصناف</h3><p className="muted">التعديل متاح قبل الاحتساب والاعتماد فقط، مع تسجيل كل تغيير في سجل العمليات.</p></div>
                <div className="quick-actions">
                  {Array.from(new Map(selected.lines.filter(line => line.source_invoice_id).map(line => [Number(line.source_invoice_id), line.external_invoice_no || `فاتورة #${line.source_invoice_id}`])).entries()).map(([id, name]) => {
                    const invoiceLines = selected.lines.filter(line => line.source_invoice_id === id);
                    return <button key={id} className="secondary" disabled={busy || !invoiceLines.every(isReturnLineEditable) || invoiceLines.length === selected.lines.length} onClick={() => removeReturnInvoice(id, String(name))}>حذف الفاتورة {String(name)}</button>;
                  })}
                  {Array.from(new Map(selected.lines.filter(line => !line.source_invoice_id && line.external_invoice_no && line.original_invoice_date).map(line => [String(line.external_invoice_no) + "|" + String(line.original_invoice_date), { no: String(line.external_invoice_no), date: String(line.original_invoice_date) }])).values()).map(group => {
                    const groupLines = selected.lines.filter(line => !line.source_invoice_id && line.external_invoice_no === group.no && line.original_invoice_date === group.date);
                    const groupCount = groupLines.length;
                    const groupEditable = groupLines.every(isReturnLineEditable);
                    return <span key={group.no + "|" + group.date}>
                      <button className="secondary" disabled={busy || !groupEditable} onClick={() => editExternalReturnInvoice(group.no, group.date)}>تعديل الفاتورة {group.no}</button>
                      <button className="secondary" disabled={busy || !groupEditable || groupCount === selected.lines.length} onClick={() => removeExternalReturnInvoice(group.no, group.date)}>حذف الفاتورة {group.no}</button>
                    </span>;
                  })}
                </div>
              </div>
            )}
            <h3>الأصناف والفحص</h3>
            <div className="table-wrap"><table><thead><tr><th>الصنف</th><th>الكمية المطلوبة</th><th>سعر الوحدة</th><th title="قيمة المخزون عند قبول مرتجع المبيعات">تكلفة المخزون</th><th>مقبول</th><th>مرفوض</th><th>سبب الرفض</th><th>استهلاك يدوي (بعد 12 شهرًا)</th><th>سبب الاستهلاك</th><th>الإجراء</th></tr></thead><tbody>
              {selected.lines.map(line => {
                const draft = lineEditDrafts[line.id] || { item_id: String(line.item_id), original_unit_price: line.original_unit_price, original_unit_cost: line.original_unit_cost || "" };
                const canEdit = ["received", "inspecting"].includes(selected.status) && hasPermission("change_returnheader");
                const canEditLine = canEdit && isReturnLineEditable(line);
                return <tr key={line.id}>
                  <td>
                    {!line.source_invoice_id && !line.source_customer_return_line_id && canEditLine
                      ? <select value={draft.item_id} onChange={e=>{const item=items.find(x=>String(x.id)===e.target.value);setLineEditDrafts(p=>({...p,[line.id]:{...draft,item_id:e.target.value,original_unit_price:selected.return_type==="sales" ? (item?.default_sale_price ?? "") : (item?.default_cost_price ?? ""),original_unit_cost:item?.default_cost_price ?? ""}}));}}>{items.map(item=><option key={item.id} value={item.id}>{item.name} · {item.code} · {((selected.return_type === "sales" ? item.default_sale_price : item.default_cost_price) != null ? money((selected.return_type === "sales" ? item.default_sale_price : item.default_cost_price)!) : "السعر غير محدد")}</option>)}</select>
                      : <b>{line.item_name}</b>}
                    <small>{line.item_code}{line.item_model ? ` · ${line.item_model}` : ""}</small>
                    {line.external_invoice_no && <small>الفاتورة: {line.external_invoice_no} · التاريخ: {line.original_invoice_date || "غير محدد"}</small>}
                    {line.source_customer_return_line_id && <small>مصدر مرتجع العميل: #{line.source_customer_return_line_id}</small>}
                  </td>
                  <td>{line.requested_quantity}</td>
                  <td>{!line.source_invoice_id && canEditLine ? <input type="number" min="0" step="0.01" value={draft.original_unit_price} onChange={e=>setLineEditDrafts(p=>({...p,[line.id]:{...draft,original_unit_price:e.target.value}}))}/> : money(line.original_unit_price)}</td>
                  <td>{!line.source_invoice_id && canEditLine ? <input type="number" min="0" step="0.0001" value={draft.original_unit_cost} onChange={e=>setLineEditDrafts(p=>({...p,[line.id]:{...draft,original_unit_cost:e.target.value}}))}/> : line.original_unit_cost === null ? "—" : money(line.original_unit_cost)}</td>
                  <td><input disabled={!!line.pieces?.length || !canEdit} value={inspection[line.id]?.accepted ?? line.accepted_quantity} onChange={e => setInspection(p => ({...p, [line.id]: {...p[line.id], accepted: e.target.value}}))}/></td>
                  <td><input disabled={!canEdit} value={inspection[line.id]?.rejected ?? line.rejected_quantity} onChange={e => setInspection(p => ({...p, [line.id]: {...p[line.id], rejected: e.target.value}}))}/></td>
                  <td><input disabled={!!line.pieces?.length || !canEdit} placeholder="سبب الرفض" value={inspection[line.id]?.reason ?? ""} onChange={e => setInspection(p => ({...p, [line.id]: {...p[line.id], reason: e.target.value}}))}/></td>
                  <td><input type="number" min="0" step="0.01" disabled={!hasPermission("change_returnheader") || selected.status !== "inspecting" || selected.return_type !== "sales"} placeholder="مبلغ يدوي" value={manualInputs[line.id]?.amount ?? ""} onChange={e => setManualInputs(p => ({...p, [line.id]: {...p[line.id], amount: e.target.value}}))}/></td>
                  <td><input disabled={!hasPermission("change_returnheader") || selected.status !== "inspecting" || selected.return_type !== "sales"} placeholder="سبب الاستهلاك اليدوي" value={manualInputs[line.id]?.reason ?? ""} onChange={e => setManualInputs(p => ({...p, [line.id]: {...p[line.id], reason: e.target.value}}))}/></td>
                  <td>
                    {canEdit ? <><button className="small-primary" disabled={busy} onClick={() => void inspectLine(line)}>حفظ الفحص</button>
                      {!line.source_invoice_id && <button className="secondary" disabled={busy || !canEditLine} onClick={() => void saveExternalLine(line)}>حفظ بيانات الصنف</button>}
                      <button className="secondary" disabled={busy || !canEditLine} onClick={() => changeReturnQuantity(line)}>تعديل الكمية</button>
                      <button className="secondary" disabled={busy || !canEditLine} onClick={() => removeReturnLine(line)}>حذف الصنف</button></> : line.calculation ? <span>{money(line.calculation.customer_due)}</span> : "—"}
                  </td>
                </tr>;
              })}
            </tbody></table></div>
            {selected.lines.filter(line=>line.pieces?.length).map(line=><div key={line.id}><h4>تفاصيل قطع {line.item_name}</h4><div className="table-wrap"><table><thead><tr><th>كود القطعة</th><th>تاريخ الإنتاج</th><th>الشركة</th><th>حالة الفحص</th><th>سبب الرفض</th>{selected.return_type === "sales" && <><th>أساس تاريخ الاستهلاك (موحد للفاتورة)</th><th>قيمة الاستهلاك</th><th>سبب الاستهلاك اليدوي</th></>}{["received","inspecting"].includes(selected.status) && hasPermission("change_returnheader") && <th>حفظ التعديلات</th>}</tr></thead><tbody>{line.pieces?.map(piece=>{
              const draft = pieceEditDrafts[piece.id] || {piece_code:piece.piece_code,production_date:piece.production_date || "",supplier_id:piece.supplier_id ? String(piece.supplier_id) : ""};
              const activeItem = items.find(item=>item.id===line.item_id);
              const companyOptions = suppliers.filter(supplier=>(activeItem?.supplier_ids || []).includes(supplier.id));
              const canEditPiece = ["received","inspecting"].includes(selected.status) && hasPermission("change_returnheader") && piece.inspection_status === "pending";
              return <tr key={piece.id}>
                <td>{piece.source_piece_code && <small>قطعة العميل الأصلية: {piece.source_piece_code}</small>}<input disabled={!canEditPiece} value={draft.piece_code} onChange={e=>setPieceEditDrafts(p=>({...p,[piece.id]:{...draft,piece_code:e.target.value}}))}/></td>
                <td><input type="date" disabled={!canEditPiece} value={draft.production_date} onChange={e=>setPieceEditDrafts(p=>({...p,[piece.id]:{...draft,production_date:e.target.value}}))}/></td>
                <td>{companyOptions.length ? <select disabled={!canEditPiece} value={draft.supplier_id} onChange={e=>setPieceEditDrafts(p=>({...p,[piece.id]:{...draft,supplier_id:e.target.value}}))}><option value="">اختر الشركة</option>{companyOptions.map(company=><option key={company.id} value={company.id}>{company.name}</option>)}</select> : "—"}</td>
                <td><select disabled={!hasPermission("change_returnheader") || !["received","inspecting"].includes(selected.status)} value={pieceInspection[piece.id]?.inspection_status || piece.inspection_status} onChange={e=>setPieceInspection(p=>({...p,[piece.id]:{...p[piece.id],inspection_status:e.target.value}}))}><option value="pending">قيد الفحص</option><option value="accepted">مقبول</option><option value="rejected">مرفوض</option></select>{["received","inspecting"].includes(selected.status) && hasPermission("change_returnheader") && <button type="button" disabled={busy || !pieceInspection[piece.id] || !["accepted","rejected"].includes(pieceInspection[piece.id]?.inspection_status || "")} onClick={()=>void action("inspect",{line_id:line.id,pieces:[{id:piece.id,...pieceInspection[piece.id]}]})}>حفظ فحص القطعة</button>}</td>                <td><input disabled={!hasPermission("change_returnheader") || !["received","inspecting"].includes(selected.status) || (pieceInspection[piece.id]?.inspection_status || piece.inspection_status)!=="rejected"} value={pieceInspection[piece.id]?.rejection_reason || ""} placeholder="سبب رفض القطعة" onChange={e=>setPieceInspection(p=>({...p,[piece.id]:{...p[piece.id],rejection_reason:e.target.value}}))}/></td>
                {selected.return_type === "sales" && <><td><select disabled={selected.status!=="inspecting" || piece.inspection_status!=="accepted"} value={pieceManualInputs[piece.id]?.date_basis || piece.consumption_date_basis || "invoice"} onChange={e=>{const basis=e.target.value;setPiecePreviews({});const groupKey=(candidate:ReturnLine)=>candidate.source_invoice_id?(`invoice:${candidate.source_invoice_id}`):candidate.external_invoice_no?(`external:${candidate.external_invoice_no}:${candidate.original_invoice_date||""}`):`return:${selected.id}`;const targetKey=groupKey(line);setPieceManualInputs(previous=>{const next={...previous};selected.lines.filter(candidate=>groupKey(candidate)===targetKey).forEach(candidate=>(candidate.pieces||[]).forEach(target=>{next[target.id]={...next[target.id],date_basis:basis,amount:"",reason:""};}));return next;});}}><option value="invoice">تاريخ الفاتورة</option><option value="production">تاريخ الإنتاج</option></select></td><td>{piecePreviews[piece.id]?.manual ? <input type="number" min="0" step="0.01" placeholder="أدخل الاستهلاك بعد 12 شهرًا" value={pieceManualInputs[piece.id]?.amount || ""} onChange={e=>setPieceManualInputs(p=>({...p,[piece.id]:{...p[piece.id],amount:e.target.value,reason:p[piece.id]?.reason || ""}}))}/> : <span>{piecePreviews[piece.id]?.amount != null ? money(piecePreviews[piece.id].amount ?? 0) : pieceManualInputs[piece.id]?.date_basis ? "تعذر حساب القيمة" : piece.consumption_amount != null ? money(piece.consumption_amount) : "اختر نوع التاريخ لعرض القيمة"}</span>}</td><td>{piecePreviews[piece.id]?.manual ? <input placeholder="سبب الاستهلاك اليدوي" value={pieceManualInputs[piece.id]?.reason || ""} onChange={e=>setPieceManualInputs(p=>({...p,[piece.id]:{...p[piece.id],reason:e.target.value,amount:p[piece.id]?.amount || ""}}))}/> : "—"}</td></>}
                {canEditPiece && <td><button className="small-primary" disabled={busy} onClick={()=>void savePieceDetails(line,piece)}>حفظ</button></td>}
              </tr>;
            })}</tbody></table></div></div>)}
            {selected.status === "inspecting" && hasPermission("change_returnheader") && <div className="form-grid"><label>تاريخ حساب الاستهلاك<input type="date" required value={consumptionCalculationDate} onChange={e=>{setPiecePreviews({});setPieceManualInputs(p=>Object.fromEntries(Object.entries(p).map(([id,value])=>[id,{...value,amount:"",reason:""}])));setConsumptionCalculationDate(e.target.value);}}/></label></div>}{selected.status === "inspecting" && hasPermission("change_returnheader") && <button className="primary" disabled={busy || !consumptionCalculationDate} onClick={() => { const manual: Record<string, { amount: string; reason: string; date_basis?: string }> = {}; Object.entries(manualInputs).forEach(([id, value]) => { if (value.amount.trim() || value.reason.trim()) manual[id] = value; }); Object.entries(pieceManualInputs).forEach(([id, value]) => { if (value.amount.trim() || value.reason.trim() || value.date_basis) manual["piece:"+id] = value; }); void action("calculate", { manual_inputs: manual, calculation_date: consumptionCalculationDate }); }}>احتساب الاستهلاك والمستحقات</button>}
            {selected.status === "calculated" && hasPermission("change_returnheader") && <button className="primary" disabled={busy} onClick={() => void action("approve")}>اعتماد المرتجع</button>}
            {selected.status === "approved" && hasPermission("change_returnheader") && <button className="primary" disabled={busy} onClick={() => void action("post", { idempotency_key: `ui-post-${selected.id}` })}>ترحيل المرتجع</button>}
            {selected.status === "posted" && isSuperuser && <section className="create-box">
              <h3>تصحيح أسعار المرتجع المرحّل</h3>
              <p>يُعاد احتساب المستحقات بحركات مقابلة دون حذف الحركات الأصلية.</p>
              {selected.lines.map(line => <div className="form-grid" key={line.id}>
                <strong>{line.item_name}</strong>
                <span>السعر الحالي: {money(line.original_unit_price)}</span>
                <label>السعر الجديد<input aria-label={`السعر الجديد ${line.item_name}`} type="number" min="0" step="0.01" value={postedPriceDrafts[line.id] ?? ""} placeholder={String(line.original_unit_price)} onChange={e=>setPostedPriceDrafts(p=>({...p,[line.id]:e.target.value}))}/></label>
              </div>)}
              <div className="form-grid">
                <label>سبب تصحيح السعر<input maxLength={500} value={postedPriceReason} onChange={e=>setPostedPriceReason(e.target.value)}/></label>
                <button className="primary" disabled={busy || !postedPriceReason.trim() || !selected.lines.some(line=>postedPriceDrafts[line.id]?.trim() && Number.isFinite(Number(postedPriceDrafts[line.id])) && Number(postedPriceDrafts[line.id]) >= 0 && Number(postedPriceDrafts[line.id]) !== Number(line.original_unit_price))} onClick={()=>void savePostedPriceCorrections()}>حفظ تصحيح الأسعار</button>
              </div>
            </section>}
            {selected.status === "posted" && isSuperuser && <section className="create-box">
              <h3>تصحيح قطع المرتجع المرحّل</h3>
              <p>عدّل حالة القطعة أو كودها أو تاريخ إنتاجها. كل تغيير يُسجل بسبب تصحيح مستقل ويُعاد احتساب الأرصدة وفق الحركات المقابلة.</p>
              {selected.lines.filter(line => (line.pieces || []).length > 0).map(line => <div className="table-wrap" key={line.id}>
                <h4>{line.item_name} · المطلوب {line.requested_quantity}</h4>
                <table><thead><tr><th>كود القطعة</th><th>الحالة</th><th>سبب الرفض</th><th>تاريخ الإنتاج</th><th>استهلاك يدوي</th><th>سبب الاستهلاك اليدوي</th><th>حذف</th></tr></thead>
                  <tbody>{(line.pieces || []).map(piece => {
                    const draft = postedPieceDrafts[piece.id] || {
                      inspection_status: piece.inspection_status,
                      rejection_reason: piece.rejection_reason || "",
                      piece_code: piece.piece_code,
                      production_date: piece.production_date || "",
                      manual_consumption_amount: "",
                      manual_reason: "",
                    };
                    return <tr key={piece.id}>
                      <td><input value={draft.piece_code} maxLength={15} onChange={e=>setPostedPieceDrafts(p=>({...p,[piece.id]:{...draft,piece_code:e.target.value}}))}/></td>
                      <td><select value={draft.inspection_status} onChange={e=>setPostedPieceDrafts(p=>({...p,[piece.id]:{...draft,inspection_status:e.target.value}}))}><option value="accepted">مقبول</option><option value="rejected">مرفوض</option></select></td>
                      <td><input value={draft.rejection_reason} maxLength={500} disabled={draft.inspection_status!=="rejected"} onChange={e=>setPostedPieceDrafts(p=>({...p,[piece.id]:{...draft,rejection_reason:e.target.value}}))}/></td>
                      <td><input type="date" value={draft.production_date} onChange={e=>setPostedPieceDrafts(p=>({...p,[piece.id]:{...draft,production_date:e.target.value}}))}/></td>
                      <td><input type="number" min="0" step="0.01" value={draft.manual_consumption_amount} onChange={e=>setPostedPieceDrafts(p=>({...p,[piece.id]:{...draft,manual_consumption_amount:e.target.value}}))}/></td>
                      <td><input value={draft.manual_reason} maxLength={500} onChange={e=>setPostedPieceDrafts(p=>({...p,[piece.id]:{...draft,manual_reason:e.target.value}}))}/></td>
                      <td><input type="checkbox" aria-label="حذف القطعة" checked={(postedPieceDeletes[line.id] || []).includes(piece.id)} onChange={e=>setPostedPieceDeletes(p=>({...p,[line.id]:e.target.checked ? [...(p[line.id] || []),piece.id] : (p[line.id] || []).filter(id=>id!==piece.id)}))}/></td>
                    </tr>;
                  })}</tbody>
                </table>
              </div>)}
              <div className="form-grid"><label>سبب تعديل بيانات القطع الحالية<input maxLength={500} value={postedCorrectionReason} onChange={e=>setPostedCorrectionReason(e.target.value)}/></label>
                <button className="primary" disabled={busy || !postedCorrectionReason.trim() || !Object.keys(postedPieceDrafts).length} onClick={()=>void savePostedPieceCorrections()}>حفظ تعديلات القطع الحالية</button>
              </div>
              <h4>إضافة أو حذف قطع</h4>
              {selected.lines.map(line => {
                const additions = postedPieceAdds[line.id] || [];
                const source = postedCustomerSources.find(x => x.id === line.source_customer_return_line_id && x.item_id === line.item_id);
                const supplierIds = items.find(x => x.id === line.item_id)?.supplier_ids || [];
                return <div className="create-box" key={`piece-set-${line.id}`}>
                  <b>{line.item_name} · {line.pieces?.length || 0} قطعة مسجلة</b>
                  <button type="button" className="secondary" disabled={busy} onClick={()=>setPostedPieceAdds(p=>({...p,[line.id]:[...(p[line.id] || []),{status:"accepted",reason:"",production_date:"",consumption_date_basis:"invoice",manual_consumption_amount:"",manual_reason:"",source_customer_piece_id:"",supplier_id:""}]}))}>＋ إضافة قطعة جديدة</button>
                  {additions.map((draft,index) => <div className="form-grid" key={index}>
                    <label>حالة القطعة الجديدة<select value={draft.status} onChange={e=>setPostedPieceAdds(p=>({...p,[line.id]:(p[line.id] || []).map((x,i)=>i===index?{...x,status:e.target.value as "accepted"|"rejected"}:x)}))}><option value="accepted">مقبول</option><option value="rejected">مرفوض</option></select></label>
                    {draft.status === "rejected" && <label>سبب الرفض<input maxLength={500} value={draft.reason} onChange={e=>setPostedPieceAdds(p=>({...p,[line.id]:(p[line.id] || []).map((x,i)=>i===index?{...x,reason:e.target.value}:x)}))}/></label>}
                    {selected.return_type === "sales" ? <>
                      <label>أساس تاريخ الاستهلاك<select value={draft.consumption_date_basis} onChange={e=>setPostedPieceAdds(p=>({...p,[line.id]:(p[line.id] || []).map((x,i)=>i===index?{...x,consumption_date_basis:e.target.value as "invoice"|"production"}:x)}))}><option value="invoice">تاريخ الفاتورة</option><option value="production">تاريخ الإنتاج</option></select></label>
                      {draft.consumption_date_basis === "production" && <label>تاريخ الإنتاج<input type="date" value={draft.production_date} onChange={e=>setPostedPieceAdds(p=>({...p,[line.id]:(p[line.id] || []).map((x,i)=>i===index?{...x,production_date:e.target.value}:x)}))}/></label>}
                      {supplierIds.length > 1 && <label>الشركة المسؤولة<select value={draft.supplier_id} onChange={e=>setPostedPieceAdds(p=>({...p,[line.id]:(p[line.id] || []).map((x,i)=>i===index?{...x,supplier_id:e.target.value}:x)}))}><option value="">اختر الشركة</option>{suppliers.filter(x=>supplierIds.includes(x.id)).map(x=><option key={x.id} value={x.id}>{x.name}</option>)}</select></label>}
                      {draft.status === "accepted" && <><label>استهلاك يدوي عند الحاجة<input type="number" min="0" step="0.01" value={draft.manual_consumption_amount} onChange={e=>setPostedPieceAdds(p=>({...p,[line.id]:(p[line.id] || []).map((x,i)=>i===index?{...x,manual_consumption_amount:e.target.value}:x)}))}/></label><label>سبب الاستهلاك اليدوي<input maxLength={500} value={draft.manual_reason} onChange={e=>setPostedPieceAdds(p=>({...p,[line.id]:(p[line.id] || []).map((x,i)=>i===index?{...x,manual_reason:e.target.value}:x)}))}/></label></>}
                    </> : <label>قطعة العميل المصدر<select value={draft.source_customer_piece_id} onChange={e=>{const chosen=source?.available_pieces.find(x=>x.id===Number(e.target.value));setPostedPieceAdds(p=>({...p,[line.id]:(p[line.id] || []).map((x,i)=>i===index?{...x,source_customer_piece_id:e.target.value,production_date:chosen?.production_date || ""}:x)}));}}><option value="">اختر قطعة مصدر متاحة</option>{(source?.available_pieces || []).map(x=><option key={x.id} value={x.id}>{x.piece_code}{x.production_date ? ` · ${x.production_date}` : ""}</option>)}</select></label>}
                    <button type="button" className="secondary" onClick={()=>setPostedPieceAdds(p=>({...p,[line.id]:(p[line.id] || []).filter((_,i)=>i!==index)}))}>إزالة من قائمة الإضافة</button>
                  </div>)}
                  {(postedPieceDeletes[line.id] || []).length > 0 && <small>سيتم حذف {(postedPieceDeletes[line.id] || []).length} قطعة وتحرير تخصيصها إن كان مرتجع مورد.</small>}
                </div>;
              })}
              <div className="form-grid"><label>سبب إضافة أو حذف القطع<input maxLength={500} value={postedPieceSetReason} onChange={e=>setPostedPieceSetReason(e.target.value)}/></label>
                <button className="primary" disabled={busy || !postedPieceSetReason.trim() || (!Object.values(postedPieceAdds).some(x=>x.length) && !Object.values(postedPieceDeletes).some(x=>x.length))} onClick={()=>void savePostedPieceSetChanges()}>حفظ الإضافة والحذف مع تسوية المخزون والأرصدة</button>
              </div>
            </section>}
            {isSuperuser && <div className="form-grid"><label>تصحيح ملاحظات المرتجع<textarea maxLength={5000} value={adminNotes} onChange={e=>setAdminNotes(e.target.value)}/></label><label>سبب تعديل الملاحظات<input maxLength={500} value={adminNotesReason} onChange={e=>setAdminNotesReason(e.target.value)}/></label><button className="secondary" disabled={busy || !adminNotesReason.trim() || adminNotes === (selected.notes || "")} onClick={()=>void editReturn({action:"admin_correct_notes",notes:adminNotes,reason:adminNotesReason})}>حفظ تصحيح الملاحظات</button></div>}
            {isSuperuser && Object.entries(adminReferences).map(([referenceKey, draft]) => <div className="form-grid" key={referenceKey}>
          <label>رقم الفاتورة الخارجية الحالي<input value={draft.oldNo} readOnly /></label><label>تاريخ الفاتورة<input value={draft.date} readOnly /></label>
          <label>الرقم الصحيح<input maxLength={60} value={draft.value} onChange={e=>setAdminReferences(p=>({...p,[referenceKey]:{...draft,value:e.target.value}}))} /></label>
          <label>سبب تصحيح رقم الفاتورة<input maxLength={500} value={draft.reason} onChange={e=>setAdminReferences(p=>({...p,[referenceKey]:{...draft,reason:e.target.value}}))} /></label>
          <button className="secondary" disabled={busy || !draft.reason.trim() || !draft.value.trim() || draft.value.trim()===draft.oldNo} onClick={()=>void editReturn({action:"admin_correct_external_reference",old_external_invoice_no:draft.oldNo,original_invoice_date:draft.date,external_invoice_no:draft.value,reason:draft.reason})}>حفظ تصحيح رقم الفاتورة</button>
        </div>)}
        {selected.status === "posted" && isSuperuser && <div className="form-grid"><label>سبب عكس المرتجع المرحّل<input maxLength={500} value={reversalReason} onChange={e=>setReversalReason(e.target.value)} placeholder="سبب التصحيح الإلزامي"/></label><button className="secondary" disabled={busy || !reversalReason.trim()} onClick={()=>void action("reverse", {reason: reversalReason})}>عكس المرتجع بحركات مقابلة</button></div>}
            {selected.status === "calculated" || selected.status === "approved" || selected.status === "posted" ? <div className="calc-summary"><b>نتيجة الحساب</b><span>{selected.return_type === "sales" ? "مستحق العميل" : "مستحق المورد"}: {money(totalDue)}</span>{selected.lines.map(x => x.calculation && <small key={x.id}>{x.item_name}: قيمة المقبول {money(x.calculation.accepted_gross)} · الاستهلاك {money(x.calculation.consumption_amount)} · الصافي {money(x.calculation.customer_due)} · مدة الاستخدام {x.calculation.elapsed_months} شهر · {x.calculation.consumption_type === "manual" ? "استهلاك يدوي" : x.calculation.consumption_type === "fixed" ? "مبلغ ثابت للوحدة" : x.calculation.consumption_type === "mixed" ? "استهلاك حسب كل قطعة" : "نسبة مئوية"} · قيمة السياسة {x.calculation.consumption_rate_or_unit} {x.calculation.consumption_type === "percent" ? "%" : "جنيه"} {x.calculation.applied_tier ? `· الشريحة ${x.calculation.applied_tier}` : ""} · تاريخ الفاتورة {x.calculation.invoice_date_snapshot} · تاريخ الحساب {x.calculation.calculation_date}{x.calculation.manual_reason ? ` · السبب: ${x.calculation.manual_reason}` : ""}</small>)}</div> : null}
            {selected.return_type === "sales" && selected.status === "posted" && visibleTabs.has("return-settlements") && <button className="primary" onClick={() => { setSelected(null); setTab("return-settlements"); }}>فتح تسوية مستحقات المرتجع</button>}
            <button className="secondary" onClick={() => setSelected(null)}>العودة للقائمة</button>
          </section>
        ) : tab === "returns" ? (
          <section className="panel">
            <div className="panel-head"><div><span className="eyebrow">RETURNS REGISTER</span><h2>سجل طلبات المرتجعات</h2><p>استلام الطلب ثم فحص الكميات وحساب المستحقات واعتمادها وترحيلها.</p></div>{canCreateReturn && <button className="primary" onClick={() => { setNewOpen(v => !v); setError(""); }}>＋ استلام طلب مرتجع</button>}</div>
            {newOpen && <div className="create-box">
              <h3>طلب مرتجع جديد</h3>
              <div className="form-grid">
                <label>نوع المرتجع<select value={returnType} onChange={e => { setReturnType(e.target.value as "sales" | "purchase"); setInvoiceIds([]); setInvoice(null); setInvoices([]); setManualPartyId(""); }}><option value="sales">مرتجع مبيعات</option><option value="purchase">مرتجع مشتريات</option></select></label>
                <label>مصدر المرتجع<select value={sourceMode} onChange={e => { setSourceMode(e.target.value as "invoice" | "external" | "none"); setInvoiceIds([]); setInvoice(null); setInvoices([]); setError(""); }}><option value="invoice">اختيار فاتورة موجودة بالنظام</option><option value="external">إدخال فاتورة خارجية يدويًا</option><option value="none">بدون فاتورة نهائيًا</option></select></label>
                <div className="field-hint">رقم المرتجع سيتم إنشاؤه تلقائيًا عند الحفظ.</div>
                <label>المخزن<select value={warehouseId} onChange={e => setWarehouseId(e.target.value)}><option value="">اختر المخزن</option>{warehouses.filter(w => sourceMode !== "invoice" ? !manualBranchId || w.branch_id === Number(manualBranchId) : !invoice || w.branch_id === invoice.branch_id).map(w => <option key={w.id} value={w.id}>{w.name} · {w.code}</option>)}</select></label>
              </div>
              {sourceMode === "invoice" ? <>
                <label>اختيار فاتورة سابقة من النظام
                  <select value="" disabled={busy} onChange={e => {
                    const selectedInvoice = invoices.find(inv => inv.id === Number(e.target.value)) || null;
                    if (!selectedInvoice) return;
                    const next = returnType === "sales" ? (invoiceIds.includes(selectedInvoice.id) ? invoiceIds : [...invoiceIds,selectedInvoice.id]) : [selectedInvoice.id];
                    if (selectedInvoices.length && (selectedInvoices[0].party_id !== selectedInvoice.party_id || selectedInvoices[0].branch_id !== selectedInvoice.branch_id)) { setError("اختر فواتير لنفس العميل والفرع فقط."); return; }
                    setInvoiceIds(next); setInvoice(selectedInvoice);
                    if (selectedInvoice) {
                      const matchingWarehouse = warehouses.find(w => w.branch_id === selectedInvoice.branch_id);
                      setWarehouseId(matchingWarehouse ? String(matchingWarehouse.id) : "");
                    }
                  }}>
                    <option value="">اختر فاتورة مبيعات/مشتريات مرحلة</option>
                    {invoices.map(inv => <option key={inv.id} value={inv.id}>{inv.invoice_no} · {inv.party_name} · {inv.invoice_date}</option>)}
                  </select>
                </label>
                <div className="field-hint">{busy ? "جارٍ تحميل الفواتير السابقة..." : invoices.length ? `تم تحميل ${invoices.length} فاتورة مرحلة. اختر الفاتورة لعرض أصنافها.` : "لا توجد فواتير مرحلة من هذا النوع حتى الآن."}</div>
                {selectedInvoices.map(inv => <div key={inv.id}><h4>أصناف الفاتورة {inv.invoice_no} — تاريخ الفاتورة: {inv.invoice_date} <button type="button" onClick={()=>{setInvoiceIds(ids=>ids.filter(id=>id!==inv.id));setQuantities(q=>{const next={...q};inv.lines.forEach(l=>delete next[l.source_line_id]);return next;});}}>إزالة الفاتورة</button></h4><div className="table-wrap"><table><thead><tr><th>الصنف</th><th>الكمية الأصلية</th><th>المتاح للارتجاع</th><th>كمية المرتجع</th><th>بيانات القطع</th></tr></thead><tbody>{inv.lines.map(line => <tr key={line.source_line_id}><td>{line.item_name}<small>{line.item_code}{line.item_model ? ` · ${line.item_model}` : ""}</small>{sourceSelect(line.item_id)}</td><td>{line.quantity}</td><td>{line.available_quantity}</td><td><input type="number" min="0" max={line.available_quantity} step="1" value={quantities[line.source_line_id] || ""} onChange={e => setQuantities(p => ({...p, [line.source_line_id]: e.target.value}))}/></td><td><ReturnPieceFields item={items.find(x=>x.id===line.item_id)} quantity={quantities[line.source_line_id] || ""} requestDate={localDate()} pieces={pieceInputs["invoice:"+line.source_line_id]} suppliers={suppliers} requireSource={returnType==="purchase"} sourcePieces={customerSources.find(x=>x.id===Number(selectedSources[line.item_id]))?.available_pieces} onChange={pieces=>setPieceInputs(p=>({...p,["invoice:"+line.source_line_id]:pieces}))}/></td></tr>)}</tbody></table></div></div>)}{selectedInvoices.length > 0 && <button className="primary" disabled={busy || !warehouseId} onClick={() => void createReturn()}>حفظ واستلام الطلب</button>}
              {returnType === "sales" && <div><button type="button" className="secondary" onClick={()=>setManualLines(rows=>[...rows,{rowId:nextManualRowId.current++,invoiceGroup:0,item_id:"",quantity:"1",unit_price:"",unit_cost:"",external_invoice_no:"",original_invoice_date:""}])}>＋ إضافة صنف من فاتورة خارجية</button>{manualLines.filter(x=>x.rowId!==0 || x.item_id).map(line=><div className="form-grid" key={line.rowId}><label>رقم الفاتورة الخارجية<input value={line.external_invoice_no || ""} onChange={e=>setManualLines(rows=>rows.map(x=>x.rowId===line.rowId?{...x,external_invoice_no:e.target.value}:x))}/></label><label>تاريخ الفاتورة<input type="date" value={line.original_invoice_date || ""} onChange={e=>setManualLines(rows=>rows.map(x=>x.rowId===line.rowId?{...x,original_invoice_date:e.target.value}:x))}/></label><label>الصنف<select value={line.item_id} onChange={e=>{const item=items.find(x=>String(x.id)===e.target.value);setManualLines(rows=>rows.map(x=>x.rowId===line.rowId?{...x,item_id:e.target.value,unit_price:item?.default_sale_price ?? "",unit_cost:item?.default_cost_price ?? ""}:x));}}><option value="">اختر الصنف</option>{items.map(item=><option key={item.id} value={item.id}>{item.name}</option>)}</select></label><label>الكمية<input type="number" value={line.quantity} onChange={e=>setManualLines(rows=>rows.map(x=>x.rowId===line.rowId?{...x,quantity:e.target.value}:x))}/></label><label>السعر<input value={line.unit_price} onChange={e=>setManualLines(rows=>rows.map(x=>x.rowId===line.rowId?{...x,unit_price:e.target.value}:x))}/></label><label>التكلفة<input value={line.unit_cost} onChange={e=>setManualLines(rows=>rows.map(x=>x.rowId===line.rowId?{...x,unit_cost:e.target.value}:x))}/></label><ReturnPieceFields item={items.find(x=>x.id===Number(line.item_id))} quantity={line.quantity} requestDate={localDate()} pieces={pieceInputs["manual:"+line.rowId]} suppliers={suppliers} onChange={pieces=>setPieceInputs(p=>({...p,["manual:"+line.rowId]:pieces}))}/><button type="button" onClick={()=>setManualLines(rows=>rows.filter(x=>x.rowId!==line.rowId))}>حذف</button></div>)}</div>}
              </> : <>
                <div className="form-grid">
                  <label>{returnType === "sales" ? "العميل" : "المورد"}<select value={manualPartyId} onChange={e => setManualPartyId(e.target.value)}><option value="">اختر {returnType === "sales" ? "العميل" : "المورد"}</option>{(returnType === "sales" ? customers : suppliers).map(p => <option key={p.id} value={p.id}>{p.name} · {p.code}</option>)}</select></label>
                  <label>الفرع<select value={manualBranchId} onChange={e => { setManualBranchId(e.target.value); setWarehouseId(""); }}><option value="">اختر الفرع</option>{branches.map(b => <option key={b.id} value={b.id}>{b.name} · {b.code}</option>)}</select></label>
                  
                  {sourceMode === "none" && <label>رقم فاتورة (اختياري)<input value={manualInvoiceNo} onChange={e => setManualInvoiceNo(e.target.value)} placeholder="اكتب رقم الفاتورة إن وجد"/></label>}
                  {sourceMode === "none" && <label style={{ gridColumn: "1 / -1" }}>سبب عدم وجود الفاتورة<textarea required value={manualReason} onChange={e => setManualReason(e.target.value)} placeholder="مثال: العميل لا يحمل الفاتورة أو الفاتورة من نظام قديم"/></label>}
                  {sourceMode === "external" && <div className="field-hint">أدخل رقم وتاريخ كل فاتورة بجوار أصنافها. يمكن إضافة أصناف من فواتير مختلفة لنفس العميل والفرع دون إنشاء فواتير داخلية.</div>}
                </div>
                {sourceMode === "none" && <div className="form-grid"><label>تاريخ الفاتورة الأصلي — أساس حساب الاستهلاك<input type="date" required value={manualInvoiceDate} onChange={e => setManualInvoiceDate(e.target.value)}/></label></div>}
                {[...new Set(manualLines.map(line=>line.invoiceGroup ?? 0))].map((group,groupIndex)=>{const first=manualLines.find(line=>(line.invoiceGroup ?? 0)===group)!; return <section key={group}>
                  <h4>{sourceMode === "external" ? `الفاتورة ${groupIndex+1}` : "الأصناف والكميات والأسعار"}</h4>
                  {sourceMode === "external" && <div className="form-grid">
                    <label>رقم الفاتورة<input required value={first.external_invoice_no || ""} onChange={e=>setManualLines(rows=>rows.map(x=>(x.invoiceGroup ?? 0)===group?{...x,external_invoice_no:e.target.value}:x))}/></label>
                    <label>تاريخ الفاتورة — أساس حساب الاستهلاك<input type="date" required value={first.original_invoice_date || ""} onChange={e=>setManualLines(rows=>rows.map(x=>(x.invoiceGroup ?? 0)===group?{...x,original_invoice_date:e.target.value}:x))}/></label>
                    {groupIndex>0 && <button type="button" className="secondary" onClick={()=>setManualLines(rows=>rows.filter(x=>(x.invoiceGroup ?? 0)!==group))}>حذف الفاتورة وأصنافها</button>}
                  </div>}
                  <div className="table-wrap"><table><thead><tr><th>الصنف</th><th>الكمية</th><th>سعر الوحدة</th>{returnType === "sales" && <th title="قيمة المخزون عند قبول المرتجع">تكلفة المخزون</th>}<th>بيانات القطع</th><th></th></tr></thead><tbody>
                  {manualLines.map((line,index)=>({line,index})).filter(({line})=>(line.invoiceGroup ?? 0)===group).map(({line,index})=><tr key={line.rowId}>
<td><select value={line.item_id} onChange={e => {const id=e.target.value;const item=items.find(x=>String(x.id)===id);setManualLines(rows => rows.map((x,i) => i === index ? {...x,item_id:id,unit_price: returnType==="sales" ? (item?.default_sale_price ?? "") : (item?.default_cost_price ?? ""),unit_cost:item?.default_cost_price ?? ""} : x));}}><option value="">اختر الصنف</option>{items.map(item => <option key={item.id} value={item.id}>{item.name}{item.model ? ` · ${item.model}` : ""} · {item.code} · {((returnType === "sales" ? item.default_sale_price : item.default_cost_price) != null ? money((returnType === "sales" ? item.default_sale_price : item.default_cost_price)!) : "السعر غير محدد")}</option>)}</select>{line.item_id && sourceSelect(Number(line.item_id))}</td>
                    <td><input type="number" min="0.001" step="0.001" value={line.quantity} onChange={e => setManualLines(rows => rows.map((x,i) => i === index ? {...x,quantity:e.target.value} : x))}/></td>
                    <td><input type="number" min="0" step="0.01" value={line.unit_price} onChange={e => setManualLines(rows => rows.map((x,i) => i === index ? {...x,unit_price:e.target.value} : x))}/></td>
                    {returnType === "sales" && <td><input type="number" min="0" step="0.0001" value={line.unit_cost} onChange={e => setManualLines(rows => rows.map((x,i) => i === index ? {...x,unit_cost:e.target.value} : x))}/></td>}
                    <td><ReturnPieceFields item={items.find(x=>x.id===Number(line.item_id))} quantity={line.quantity} requestDate={localDate()} pieces={pieceInputs["manual:"+line.rowId]} suppliers={suppliers} requireSource={returnType==="purchase"} sourcePieces={customerSources.find(x=>x.id===Number(selectedSources[Number(line.item_id)]))?.available_pieces} onChange={pieces=>setPieceInputs(p=>({...p,["manual:"+line.rowId]:pieces}))}/></td>
                    <td><button className="small-primary" type="button" onClick={() => setManualLines(rows => rows.filter(x=>(x.invoiceGroup ?? 0)===group).length > 1 ? rows.filter((_,i) => i !== index) : rows.map((x,i)=>i===index?{...x,item_id:"",quantity:"1",unit_price:"0",unit_cost:""}:x))}>حذف</button></td>
                  </tr>)}

                  </tbody></table></div>
                  <button type="button" className="secondary" onClick={()=>setManualLines(rows=>[...rows,{rowId:nextManualRowId.current++,invoiceGroup:group,external_invoice_no:first.external_invoice_no,original_invoice_date:first.original_invoice_date,item_id:"",quantity:"1",unit_price:"0",unit_cost:""}])}>＋ إضافة صنف لهذه الفاتورة</button>
                </section>;})}
                {sourceMode === "external" && <button type="button" className="secondary" onClick={()=>setManualLines(rows=>[...rows,{rowId:nextManualRowId.current++,invoiceGroup:nextManualRowId.current-1,item_id:"",quantity:"1",unit_price:"0",unit_cost:"",external_invoice_no:"",original_invoice_date:""}])}>＋ إضافة فاتورة أخرى</button>}
                
                
                <button className="primary" disabled={busy || !warehouseId} onClick={() => void createReturn()}>{sourceMode === "external" ? "حفظ واستلام المرتجع بفاتورة خارجية" : "حفظ واستلام المرتجع بدون فاتورة"}</button>
              </>}
            </div>}
            <label>بحث في المرتجعات<input value={returnSearch} onChange={e=>setReturnSearch(e.target.value)} placeholder="رقم المرتجع أو أي قيمة"/></label>
            <div className="table-wrap"><table><thead><tr><th>رقم المرتجع</th><th>النوع</th><th>العميل / المورد</th><th>الفرع</th><th>التاريخ</th><th>الحالة</th><th></th></tr></thead><tbody>
              {returns.filter(row=>matchesSearch(row, returnSearch)).map(row => <tr key={row.id}><td><b>{row.return_no}</b><small>{row.source_type === "external" ? "فواتير خارجية" : row.source_type === "manual" ? "بدون فاتورة" : "مرتبط بفاتورة"}</small></td><td>{row.return_type === "sales" ? "مبيعات" : "مشتريات"}</td><td>{row.customer || row.supplier || "—"}</td><td>{row.branch}</td><td>{row.request_date}</td><td><span className="status">{labels[row.status] || row.status}</span></td><td><button className="small-primary" onClick={() => void openReturn(row.id)}>فتح</button></td></tr>)}
              {!returns.some(row=>matchesSearch(row, returnSearch)) && <tr><td colSpan={7} className="empty">لا توجد طلبات مرتجعات حتى الآن.</td></tr>}
            </tbody></table></div>
          </section>
        ) : tab === "inspection" ? (
          <section className="panel">
            <div className="panel-head"><div><span className="eyebrow">INSPECTION QUEUE</span><h2>المرتجعات التي تنتظر الفحص</h2><p>اعرض الطلبات المستلمة وتحت الفحص، وافتح الطلب لتسجيل المقبول والمرفوض لكل صنف.</p></div><button className="secondary" onClick={() => void refresh()}>تحديث القائمة ↻</button></div>
            <label>بحث في المرتجعات<input value={returnSearch} onChange={e=>setReturnSearch(e.target.value)} placeholder="رقم المرتجع أو أي قيمة"/></label>
            <div className="table-wrap"><table><thead><tr><th>رقم المرتجع</th><th>النوع</th><th>العميل / المورد</th><th>الفرع</th><th>تاريخ الاستلام</th><th>الحالة</th><th></th></tr></thead><tbody>
              {returns.filter(row => ["received", "inspecting"].includes(row.status) && matchesSearch(row, returnSearch)).map(row => <tr key={row.id}><td><b>{row.return_no}</b></td><td>{row.return_type === "sales" ? "مبيعات" : "مشتريات"}</td><td>{row.customer || row.supplier || "—"}</td><td>{row.branch}</td><td>{row.request_date}</td><td><span className="status">{labels[row.status] || row.status}</span></td><td><button className="small-primary" onClick={() => void openReturn(row.id)}>فتح للفحص</button></td></tr>)}
              {!returns.some(row => ["received", "inspecting"].includes(row.status) && matchesSearch(row, returnSearch)) && <tr><td colSpan={7} className="empty">لا توجد مرتجعات بانتظار الفحص.</td></tr>}
            </tbody></table></div>
          </section>
        ) : tab === "policies" ? (
          <section className="panel">
            <div className="panel-head"><div><span className="eyebrow">CONSUMPTION POLICY</span><h2>سياسة استهلاك الأصناف</h2><p>12 شريحة مستقلة؛ يمكن تحديد كل شهر كنسبة مئوية أو مبلغ ثابت للوحدة.</p></div></div>
            <div className="form-grid">
              <label>الصنف<select value={policyItemId} onChange={e => selectPolicyItem(e.target.value)}><option value="">اختر الصنف</option>{items.map(item => <option key={item.id} value={item.id}>{item.code} · {item.name}{item.model ? ` · ${item.model}` : ""}</option>)}</select></label>
              <label>من تاريخ<input type="date" value={policyEffectiveFrom} onChange={e => setPolicyEffectiveFrom(e.target.value)}/></label>
              <label>إلى تاريخ (فارغ لنهاية مفتوحة)<input type="date" value={policyEffectiveTo} onChange={e => setPolicyEffectiveTo(e.target.value)}/></label>
              <button type="button" onClick={() => selectPolicyItem(policyItemId)}>سياسة جديدة</button>
            </div>
            {policyItemId && <div className="table-wrap"><table><thead><tr><th>الشهر</th><th>نوع الاستهلاك</th><th>القيمة</th></tr></thead><tbody>
              {policyTiers.map((tier, index) => <tr key={tier.month_number}><td>الشهر {tier.month_number}</td><td><select value={tier.value_type} onChange={e => setPolicyTiers(p => p.map((x, i) => i === index ? { ...x, value_type: e.target.value as "percent" | "fixed" } : x))}><option value="percent">نسبة مئوية %</option><option value="fixed">مبلغ ثابت لكل وحدة</option></select></td><td><input type="number" min="0" max={tier.value_type === "percent" ? 100 : undefined} step="0.0001" value={tier.value} onChange={e => setPolicyTiers(p => p.map((x, i) => i === index ? { ...x, value: e.target.value } : x))}/></td></tr>)}
            </tbody></table></div>}
            <p className="policy-note">بعد مرور أكثر من 12 شهرًا، يطلب النظام إدخال الاستهلاك يدويًا مع السبب. حفظ سياسة بتاريخ السريان نفسه يحدّث السياسة الحالية؛ أما التاريخ الأحدث فينشئ إصدارًا جديدًا ويحفظ تاريخ السياسة السابقة.</p>
            {notice && <div className="notice">{notice}</div>}
            <button className="primary" disabled={busy || !policyItemId} onClick={() => void savePolicy()}>{policyEditId ? "حفظ التعديلات" : "حفظ سياسة الاستهلاك"}</button>
            <h3>سجل السياسات</h3>
            <div className="table-wrap"><table><thead><tr><th>الصنف</th><th>من تاريخ</th><th>حتى تاريخ</th><th>الحالة</th><th>الشرائح</th><th>آخر تعديل</th><th>المستخدم</th><th>الإجراء</th></tr></thead><tbody>
              {policies.map(p => <tr key={p.id}><td>{p.item_code} · {p.item_name}</td><td>{p.effective_from}</td><td>{p.effective_to || "مفتوحة"}</td><td><span className="status">{p.is_active ? "الأحدث" : "تاريخية"}</span></td><td>{p.tiers.length}/12</td><td>{p.history?.[0]?.at ? new Date(p.history[0].at).toLocaleString("ar-EG", { timeZone: "Africa/Cairo" }) : "غير مسجل"}</td><td>{p.history?.[0]?.user || "غير مسجل"}</td><td><button type="button" onClick={() => editPolicy(p)}>تعديل</button><details><summary>سجل التعديلات</summary>{p.history?.map((h, i) => <div key={i}><div>{new Date(h.at).toLocaleString("ar-EG", { timeZone: "Africa/Cairo" })} — {h.user || "غير مسجل"}</div><pre>{JSON.stringify({ before: h.before, after: h.after }, null, 2)}</pre></div>)}</details></td></tr>)}
              {!policies.length && <tr><td colSpan={8} className="empty">لا توجد سياسات استهلاك مسجلة.</td></tr>}
            </tbody></table></div>
          </section>
        ) : tab === "stock" ? (
          <section className="panel">
            <div className="panel-head"><div><span className="eyebrow">STOCK INQUIRY</span><h2>أرصدة المخزون حسب المخزن</h2><p>الأرصدة الفعلية المحسوبة من حركات المخزون المرحلة.</p></div><button className="secondary" disabled={busy} onClick={() => void loadStock().catch(e => setError(e instanceof Error ? e.message : "تعذر تحديث المخزون."))}>تحديث البيانات ↻</button></div>
            <div className="form-grid"><label>تصفية حسب الفرع<select value={stockBranchId} onChange={e => setStockBranchId(e.target.value)}><option value="">كل الفروع</option>{branches.map(branch => <option key={branch.id} value={branch.id}>{branch.code} · {branch.name}</option>)}</select></label><label>بحث بالصنف أو المخزن<input value={stockSearch} onChange={e => setStockSearch(e.target.value)} placeholder="اكتب كود أو اسم الصنف"/></label></div>
            <div className="detail-grid"><div><small>عدد أرصدة الأصناف</small><b>{filteredStockRows.length}</b></div><div><small>إجمالي قيمة المخزون حسب التصفية</small><b>{money(stockValueTotal.toFixed(2))}</b></div></div>
            <div className="table-wrap"><table><thead><tr><th>كود الصنف</th><th>الصنف</th><th>الفرع</th><th>المخزن</th><th>الرصيد المتاح</th><th>متوسط تكلفة الوحدة</th><th>قيمة المخزون</th></tr></thead><tbody>
              {filteredStockRows.map(row => <tr key={`${row.warehouse_id}-${row.item_id}`}><td>{row.item_code}</td><td>{row.item_name}{row.item_model ? ` · ${row.item_model}` : ""}</td><td>{row.branch_name}</td><td>{row.warehouse_name}</td><td><b>{row.on_hand_quantity}</b></td><td>{money(row.average_unit_cost)}</td><td><b>{money(row.stock_value)}</b></td></tr>)}
              {!filteredStockRows.length && <tr><td colSpan={7} className="empty">لا توجد أرصدة مخزون مطابقة.</td></tr>}
            </tbody></table></div>
            <h3>أحدث 500 حركة مخزون</h3>
            <div className="table-wrap"><table><thead><tr><th>التاريخ</th><th>الصنف</th><th>المخزن</th><th>نوع الحركة</th><th>الكمية</th><th>تكلفة الوحدة</th><th>قيمة الحركة</th><th>المرجع</th></tr></thead><tbody>
              {stockMovements.map(row => <tr key={row.id}><td>{new Date(row.created_at).toLocaleString("ar-EG")}</td><td>{row.item_name}<small>{row.item_code}{row.item_model ? ` · ${row.item_model}` : ""}</small></td><td>{row.warehouse_name}</td><td>{row.movement_type}</td><td>{row.signed_quantity}</td><td>{money(row.unit_cost)}</td><td>{money(row.movement_value)}</td><td>{row.reference_no || "—"}</td></tr>)}
              {!stockMovements.length && <tr><td colSpan={8} className="empty">لا توجد حركات مخزون مسجلة.</td></tr>}
            </tbody></table></div>
          </section>
        ) : tab === "return-settlements" ? (
          <ReturnSettlements />
        ) : tab === "master" ? (
          <MasterData />
        ) : tab === "invoices" ? (
          <Invoices />
        ) : tab === "party-balances" ? (
          <PartyBalances allowedTypes={balanceTypes} />
        ) : tab === "settlements" ? (
          <PartySettlements allowedTypes={settlementTypes} />
        ) : tab === "financial-accounts" ? (
          <FinancialAccounts />
         ) : tab === "hr-employees" ? (
          <HREmployees permissions={permissions} isSuperuser={isSuperuser} />
        ) : tab === "hr-operations" ? (
          <HROperations permissions={permissions} isSuperuser={isSuperuser} />
        ) : tab === "users" ? (
          <UserManagement />
        ) : tab === "network-settings" ? (
          <NetworkSettings />
        ) : tab === "maintenance" ? (
          <Maintenance />
        ) : tab === "settings" ? (
          <section className="panel settings-hub">
            <div className="panel-head"><div><span className="eyebrow">SYSTEM SETTINGS</span><h2>إعدادات النظام</h2><p>الوصول إلى البيانات والسياسات التي تتحكم في تشغيل نظام المرتجعات.</p></div></div>
            <div className="theme-settings"><h3>ثيم الواجهة</h3><p className="muted">اختر ألوان الواجهة بالكامل. يتم حفظ اختيارك على هذا المتصفح.</p><div className="theme-picker">{themes.map(t => <button key={t.id} type="button" className="theme-option" aria-pressed={theme === t.id} onClick={() => { setTheme(t.id); applyTheme(t.id); }}><span className="theme-swatch" style={{background:t.color}}/><span><strong>{t.name}</strong><small>{t.description}</small></span></button>)}</div></div>
            <div className="settings-grid">
              {visibleTabs.has("master") && <button className="settings-card" onClick={() => setTab("master")}><strong>البيانات الأساسية</strong><span>إدارة الأصناف والعملاء والموردين والفروع والمخازن والوحدات والتصنيفات.</span><b>فتح البيانات الأساسية ←</b></button>}
              {visibleTabs.has("policies") && <button className="settings-card" onClick={() => setTab("policies")}><strong>سياسات الاستهلاك</strong><span>ضبط شرائح الاستهلاك لكل صنف وتواريخ سريان السياسات.</span><b>فتح سياسات الاستهلاك ←</b></button>}
              {isSuperuser && <button className="settings-card" onClick={() => setTab("maintenance")}><strong>النسخ الاحتياطي والاستعادة</strong><span>إنشاء نسخ احتياطية والتحقق منها، واستعادة نسخة سابقة، أو إعادة ضبط البرنامج بالكامل بعد حفظ نسخة أمان.</span><b>فتح النسخ الاحتياطي والاستعادة ←</b></button>}
              {isSuperuser && <button className="settings-card" onClick={() => setTab("network-settings")}><strong>إعدادات الشبكة</strong><span>إدارة عناوين IP وأسماء الأجهزة المسموح لها بالاتصال، والمصادر الموثوقة للمتصفح داخل الشبكة المحلية.</span><b>فتح إعدادات الشبكة ←</b></button>}
              <div className="settings-card settings-readonly"><strong>إعدادات التشغيل الحالية</strong><span>العملة: الجنيه المصري (EGP)</span><span>وضع التشغيل: محلي دون اعتماد على الخدمات السحابية</span><small>يمكن الآن إدارة عناوين الشبكة والمصادر الموثوقة من صفحة إعدادات الشبكة.</small></div>
            </div>
          </section>
        ) : tab === "reports" ? (
          <section className="panel">
            <div className="panel-head"><div><span className="eyebrow">RETURNS REPORTS</span><h2>ملخص حركة المرتجعات</h2><p>تقرير حسب تاريخ طلب المرتجع، مع فصل مستحق العميل عن مستحق المورد.</p></div><button className="secondary" disabled={busy} onClick={() => void loadReports().catch(e => setError(e instanceof Error ? e.message : "تعذر تحديث التقرير."))}>تحديث التقرير ↻</button></div>
            <div className="form-grid"><label>من تاريخ<input type="date" value={reportFrom} onChange={e => setReportFrom(e.target.value)}/></label><label>إلى تاريخ<input type="date" value={reportTo} onChange={e => setReportTo(e.target.value)}/></label><label>الفرع<select value={reportBranchId} onChange={e => setReportBranchId(e.target.value)}><option value="">كل الفروع</option>{branches.map(branch => <option key={branch.id} value={branch.id}>{branch.code} · {branch.name}</option>)}</select></label></div>
            <div className="form-grid"><label>نوع المرتجع<select value={reportType} onChange={e => setReportType(e.target.value)}><option value="">كل الأنواع</option><option value="sales">مرتجعات العملاء</option><option value="purchase">مرتجعات الموردين</option></select></label><label>حالة المرتجع<select value={reportStatus} onChange={e => setReportStatus(e.target.value)}><option value="">كل الحالات</option>{["received","inspecting","calculated","approved","posted","rejected","cancelled"].map(status => <option key={status} value={status}>{labels[status] || status}</option>)}</select></label></div>
            <button className="secondary" type="button" disabled={!reportCurrent || !reportRows.some(row=>matchesSearch(row, reportSearch))} onClick={() => exportReturnsReport(reportRows)}>تصدير CSV متوافق مع Excel</button>
            <button className="primary" disabled={busy || reportFrom > reportTo} onClick={() => void loadReports().catch(e => setError(e instanceof Error ? e.message : "تعذر تحميل التقرير."))}>عرض التقرير</button>
            {!reportCurrent && <p className="muted">تم تغيير الفلاتر أو جارٍ تحميل التقرير. انتظر ظهور النتائج قبل التصدير.</p>}
            {reportCurrent && reportSummary && <div className="stats">
              <article><span>عدد المرتجعات</span><strong>{reportSummary.total_returns}</strong><small>داخل الفترة المحددة</small></article>
              <article><span>الكمية المقبولة</span><strong>{reportSummary.accepted_quantity}</strong><small>وحدات أصناف</small></article>
              <article><span>الكمية المرفوضة</span><strong>{reportSummary.rejected_quantity}</strong><small>وحدات أصناف</small></article>
              <article><span>مستحقات العملاء</span><strong>{money(reportSummary.customer_due)}</strong><small>مرتجعات المبيعات</small></article>
              <article><span>استهلاك المرتجعات</span><strong>{money(reportSummary.consumption_total)}</strong><small>مرتجعات المبيعات</small></article>
              <article><span>مستحقات الموردين</span><strong>{money(reportSummary.supplier_credit_total)}</strong><small>مرتجعات المشتريات</small></article>
            </div>}
            <label>بحث في التقرير<input value={reportSearch} onChange={e=>setReportSearch(e.target.value)} placeholder="ابحث في كل قيم التقرير"/></label><div className="table-wrap"><table><thead><tr><th>رقم المرتجع</th><th>النوع</th><th>العميل / المورد</th><th>الفرع</th><th>التاريخ</th><th>الحالة</th><th>مقبول</th><th>مرفوض</th><th>مستحق العميل</th><th>مستحق المورد</th></tr></thead><tbody>
              {reportCurrent && reportRows.filter(row=>matchesSearch(row, reportSearch)).map(row => <tr key={row.id}><td><b>{row.return_no}</b></td><td>{row.return_type === "sales" ? "مبيعات" : "مشتريات"}</td><td>{row.party_name}</td><td>{row.branch_name}</td><td>{row.request_date}</td><td><span className="status">{labels[row.status] || row.status}</span></td><td>{row.accepted_quantity}</td><td>{row.rejected_quantity}</td><td>{money(row.customer_due)}</td><td>{money(row.supplier_credit_total)}</td></tr>)}
              {reportCurrent && !reportRows.length && <tr><td colSpan={10} className="empty">لا توجد مرتجعات في الفترة المحددة.</td></tr>}
            </tbody></table></div>
            <DetailedReports from={reportFrom} to={reportTo} branch={reportBranchId}/>
          </section>
        ) : tab === "credit" ? (
          <section className="panel">
            <div className="panel-head"><div><span className="eyebrow">CUSTOMER CREDIT</span><h2>أرصدة العملاء وتسوية المستحقات</h2><p>استخدم الرصيد جزئيًا في مستند جديد أو سجّل استردادًا نقديًا جزئيًا.</p></div></div>
            <div className="form-grid">
              <label>العميل<select value={creditCustomerId} onChange={e => void loadCustomerCredit(e.target.value)}><option value="">اختر العميل</option>{customers.map(c => <option key={c.id} value={c.id}>{c.code} · {c.name}</option>)}</select></label>
              <label>المبلغ بالجنيه<input type="number" min="0.01" step="0.01" value={creditAmount} onChange={e => { setCreditAmount(e.target.value); setCustomerActionKey(null); setSupplierActionKey(null); }} placeholder="0.00"/></label>
              <label>مرجع مستند الشراء (للاستخدام)<input value={creditReference} onChange={e => { setCreditReference(e.target.value); setCustomerActionKey(null); setSupplierActionKey(null); }} placeholder="رقم الفاتورة أو المستند"/></label>
              <label>طريقة الاسترداد<select value={paymentMethod} onChange={e => { setPaymentMethod(e.target.value); setCustomerFinancialAccountId(""); setCustomerActionKey(null); setSupplierActionKey(null); }}><option value="cash">نقدي</option><option value="bank">تحويل بنكي</option><option value="bank_transfer">تحويل بنكي (تفصيلي)</option><option value="cheque">شيك</option></select></label>
              <label>حساب صرف الاسترداد<select value={customerFinancialAccountId} onChange={e => { setCustomerFinancialAccountId(e.target.value); setCustomerActionKey(null); }}><option value="">اختر الخزينة أو البنك</option>{customerFinancialAccounts.filter(account => (paymentMethod === "cash" ? account.account_type === "cash" : account.account_type === "bank")).map(account => <option key={account.id} value={account.id}>{account.code} · {account.name} · الرصيد {money(account.balance)}</option>)}</select></label>
            </div>
            {creditBalance !== null && <div className="credit-balance"><small>الرصيد المتاح للعميل</small><strong>{money(creditBalance)}</strong></div>}
            {creditBalance !== null && <div className="credit-ledger">
              <div className="detail-grid">
                <div><small>المديونية الافتتاحية (منفصلة عن الرصيد الدائن)</small><b>{money(creditOpeningBalance || "0")}</b></div>
                <div><small>الرصيد الحالي المتاح</small><b>{money(creditBalance)}</b></div>
              </div>
              <h3>كشف حساب العميل</h3>
              <div className="table-wrap"><table>
                <thead><tr><th>التاريخ</th><th>نوع الحركة</th><th>المرجع</th><th>مدين</th><th>دائن</th><th>الرصيد بعد الحركة</th></tr></thead>
                <tbody>
                  {creditTransactions.map(row => <tr key={row.id}>
                    <td>{row.created_at ? new Date(row.created_at).toLocaleString("ar-EG") : "—"}</td>
                    <td>{row.description}{row.return_no ? ` · ${row.return_no}` : ""}{row.notes ? <small className="field-hint">{row.notes}</small> : null}</td>
                    <td>{row.refund_no || row.document_reference || row.reference_no || "—"}</td>
                    <td>{row.direction < 0 ? money(row.amount) : "—"}</td>
                    <td>{row.direction > 0 ? money(row.amount) : "—"}</td>
                    <td><b>{money(row.balance_after)}</b></td>
                  </tr>)}
                  {creditTransactions.length === 0 && <tr><td colSpan={6} className="empty">لا توجد حركات رصيد دائن مسجلة لهذا العميل.</td></tr>}
                </tbody>
              </table></div>
            </div>}
            {notice && <div className="notice">{notice}</div>}
            <div className="quick-actions"><button disabled={busy || !creditCustomerId} onClick={() => void submitCredit("use")}>استخدام الرصيد في شراء</button><button disabled={busy || !creditCustomerId} onClick={() => void submitCredit("refund")}>استرداد نقدي جزئي</button></div>
          </section>

        ) : tab === "supplier-credit" ? (
          <section className="panel">
            <div className="panel-head"><div><span className="eyebrow">SUPPLIER CREDIT</span><h2>أرصدة الموردين وتسوية المرتجعات</h2><p>قيمة مرتجع المشتريات المقبول تُضاف كرصيد مستحق من المورد، ويمكن تسويتها جزئيًا أو استردادها نقديًا.</p></div></div>
            <div className="form-grid">
              <label>المورد<select value={creditSupplierId} onChange={e => void loadSupplierCredit(e.target.value)}><option value="">اختر المورد</option>{suppliers.map(s => <option key={s.id} value={s.id}>{s.code} · {s.name}</option>)}</select></label>
              <label>المبلغ بالجنيه<input type="number" min="0.01" step="0.01" value={creditAmount} onChange={e => { setCreditAmount(e.target.value); setSupplierActionKey(null); setCustomerActionKey(null); }} placeholder="0.00"/></label>
              <label>مرجع التسوية<input value={creditReference} onChange={e => { setCreditReference(e.target.value); setSupplierActionKey(null); setCustomerActionKey(null); }} placeholder="رقم فاتورة أو مستند المورد"/></label>
              <label>طريقة الدفع<select value={paymentMethod} onChange={e => { setPaymentMethod(e.target.value); setSupplierFinancialAccountId(""); setSupplierActionKey(null); setCustomerActionKey(null); }}><option value="cash">نقدي</option><option value="bank">تحويل بنكي</option><option value="wallet">محفظة إلكترونية</option><option value="other">أخرى</option></select></label>
            </div>
            {supplierCreditBalance !== null && <div className="credit-balance"><small>الرصيد المستحق من المورد</small><strong>{money(supplierCreditBalance)}</strong></div>}
            {notice && <div className="notice">{notice}</div>}
            <h3>استلام بضاعة بديلة ونقدية من المورد</h3>
            <div className="form-grid">
              <label>الصنف البديل (اختياري)<select value={supplierGoodsItemId} onChange={e => { setSupplierGoodsItemId(e.target.value); setSupplierGoodsUnitCost(items.find(item => String(item.id) === e.target.value)?.default_cost_price ?? ""); setSupplierActionKey(null); }}><option value="">بدون بضاعة</option>{items.map(item => <option key={item.id} value={item.id}>{item.code} · {item.name}{item.model ? ` · ${item.model}` : ""} · {(item.default_cost_price != null ? money(item.default_cost_price) : "السعر غير محدد")}</option>)}</select></label>
              <label>مخزن الاستلام<select value={supplierGoodsWarehouseId} onChange={e => { setSupplierGoodsWarehouseId(e.target.value); setSupplierActionKey(null); }}><option value="">اختر المخزن</option>{warehouses.map(w => <option key={w.id} value={w.id}>{w.name} · {w.code}</option>)}</select></label>
              <label>كمية البضاعة البديلة<input type="number" min="0.001" step="0.001" value={supplierGoodsQuantity} onChange={e => { setSupplierGoodsQuantity(e.target.value); setSupplierActionKey(null); }} placeholder="0.000"/></label>
              <label>تكلفة الوحدة المتفق عليها<input type="number" min="0.0001" step="0.0001" value={supplierGoodsUnitCost} onChange={e => { setSupplierGoodsUnitCost(e.target.value); setSupplierActionKey(null); }} placeholder="0.0000"/></label>
              <label>المبلغ النقدي المستلم<input type="number" min="0" step="0.01" value={creditAmount} onChange={e => { setCreditAmount(e.target.value); setSupplierActionKey(null); }} placeholder="0.00"/></label>
              <label>حساب استلام النقدية<select value={supplierFinancialAccountId} onChange={e => { setSupplierFinancialAccountId(e.target.value); setSupplierActionKey(null); }}><option value="">اختر حساب الخزينة أو البنك</option>{supplierFinancialAccounts.filter(account => (paymentMethod === "cash" ? account.account_type === "cash" : account.account_type === "bank")).map(account => <option key={account.id} value={account.id}>{account.code} · {account.name} ({money(account.balance)})</option>)}</select></label>
            </div>
            <div className="quick-actions"><button className="primary" disabled={busy || !creditSupplierId} onClick={() => void submitSupplierCombined()}>تسجيل استلام البضاعة والنقدية معًا</button></div>
            <div className="field-hint">قيمة البضاعة تُحسب من الكمية × تكلفة الوحدة المتفق عليها، وتُضاف للمخزون في مخزن الاستلام. لا يمكن أن يتجاوز إجمالي البضاعة والنقد رصيد المورد المتاح.</div>
            <div className="quick-actions"><button disabled={busy || !creditSupplierId || !creditAmount.trim()} onClick={() => void submitSupplierCredit("use")}>تسوية مع فاتورة/مستحق</button></div>
          </section>
        ) : (
          <>
            <section className="welcome"><div><span className="eyebrow">AHT TRADING</span><h2>إدارة المرتجعات بوضوح وتحكم كامل</h2><p>تابع طلبات المرتجعات والفحص والمبالغ المستحقة وأرصدة العملاء من مكان واحد.</p></div><div className="welcome-icon">↩</div></section>
            <div className="section-title"><h3>نظرة عامة</h3><button className="secondary" onClick={() => void refresh()}>تحديث البيانات ↻</button></div>
            <div className="stats">
              <article><span>طلبات مرتجعات جديدة</span><strong>{summary?.received_returns ?? "—"}</strong><small>بانتظار الفحص</small></article>
              <article><span>طلبات تحت الفحص</span><strong>{summary?.inspecting_returns ?? "—"}</strong><small>قيد استكمال الفحص</small></article>
              <article><span>مستحقات قيد الاعتماد</span><strong>{summary ? money(summary.pending_customer_due) : "—"}</strong><small>من المرتجعات المحسوبة والمعتمدة</small></article>
              <article><span>إجمالي أرصدة العملاء</span><strong>{summary ? money(summary.customer_credit_total) : "—"}</strong><small>الرصيد الحالي من دفتر الحركات</small></article>
              <article><span>إجمالي أرصدة الموردين</span><strong>{summary ? money(summary.supplier_credit_total) : "—"}</strong><small>مستحقات الشركة من مرتجعات المشتريات</small></article>
            </div>
            <div className="section-title"><h3>الإجراءات السريعة</h3></div><div className="quick-actions"><button onClick={() => { setTab("returns"); setNewOpen(true); }}>＋ استلام طلب مرتجع</button><button onClick={() => setTab("returns")}>⌕ متابعة طلبات المرتجعات</button></div>
          </>
        )}
        <footer>© AHT Trading — Ali Hany Technology <span>نسخة محلية مستقلة · البيانات من PostgreSQL</span></footer>
      </section>
    </main>
  );
}


function readCsrfToken() {
  return document.cookie.split("; ").find((part) => part.startsWith("csrftoken="))?.split("=")[1] || "";
}

function InitialSetupScreen({ onComplete }: { onComplete: () => void }) {
  const [companyName, setCompanyName] = useState("");
  const [firstName, setFirstName] = useState("");
  const [username, setUsername] = useState("");
  const [phone, setPhone] = useState("");
  const [taxNumber, setTaxNumber] = useState("");
  const [address, setAddress] = useState("");
  const [password, setPassword] = useState("");
  const [passwordConfirm, setPasswordConfirm] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      await fetch("/api/auth/csrf/", { credentials: "same-origin" });
      const token = readCsrfToken();
      const response = await fetch("/api/auth/initial-setup/", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json", "X-CSRFToken": token },
        body: JSON.stringify({
          company_name: companyName.trim(), first_name: firstName.trim(), username: username.trim(),
          phone: phone.trim(), tax_number: taxNumber.trim(), address: address.trim(),
          password, password_confirm: passwordConfirm,
        }),
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(data.error || "تعذر إتمام إعداد البرنامج.");
      setPassword("");
      setPasswordConfirm("");
      onComplete();
    } catch (err) {
      setError(err instanceof Error ? err.message : "حدث خطأ أثناء إعداد البرنامج.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="auth-screen" style={{ minHeight: "100vh", display: "grid", placeItems: "center", padding: 24, background: "linear-gradient(135deg,#101b32,#172b49)", direction: "rtl" }}>
      <form className="auth-card" onSubmit={submit} style={{ width: "min(100%,680px)", maxHeight: "95vh", overflowY: "auto", padding: 30, borderRadius: 20, background: "#fff", boxShadow: "0 24px 70px #0005", display: "grid", gap: 14 }}>
        <div style={{ textAlign: "center" }}>
          <div style={{ fontSize: 13, fontWeight: 800, letterSpacing: 2, color: "#64748b" }}>ALI HANY TECHNOLOGY</div>
          <h1 style={{ margin: "8px 0", color: "#14213d", fontSize: 26 }}>الإعداد الأول لبرنامج AHT Trading</h1>
          <p style={{ margin: 0, color: "#64748b" }}>أنشئ بيانات الشركة وحساب مدير النظام للبدء.</p>
        </div>
        <h3 style={{ margin: "8px 0 0", color: "#14213d" }}>بيانات الشركة</h3>
        <label style={{ display: "grid", gap: 6, color: "#24324a", fontWeight: 700 }}>اسم الشركة *
          <input required value={companyName} onChange={e => setCompanyName(e.target.value)} style={{ padding: 11, border: "1px solid #cbd5e1", borderRadius: 9, font: "inherit" }} />
        </label>
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(220px,1fr))", gap: 12 }}>
          <label style={{ display: "grid", gap: 6, color: "#24324a", fontWeight: 700 }}>الرقم الضريبي
            <input value={taxNumber} onChange={e => setTaxNumber(e.target.value)} style={{ padding: 11, border: "1px solid #cbd5e1", borderRadius: 9, font: "inherit" }} />
          </label>
          <label style={{ display: "grid", gap: 6, color: "#24324a", fontWeight: 700 }}>الهاتف
            <input value={phone} onChange={e => setPhone(e.target.value)} style={{ padding: 11, border: "1px solid #cbd5e1", borderRadius: 9, font: "inherit" }} />
          </label>
        </div>
        <label style={{ display: "grid", gap: 6, color: "#24324a", fontWeight: 700 }}>العنوان
          <textarea value={address} onChange={e => setAddress(e.target.value)} rows={2} style={{ padding: 11, border: "1px solid #cbd5e1", borderRadius: 9, font: "inherit" }} />
        </label>
        <h3 style={{ margin: "8px 0 0", color: "#14213d" }}>حساب مدير النظام الأول</h3>
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(220px,1fr))", gap: 12 }}>
          <label style={{ display: "grid", gap: 6, color: "#24324a", fontWeight: 700 }}>اسم المدير بالكامل *
            <input required value={firstName} onChange={e => setFirstName(e.target.value)} style={{ padding: 11, border: "1px solid #cbd5e1", borderRadius: 9, font: "inherit" }} />
          </label>
          <label style={{ display: "grid", gap: 6, color: "#24324a", fontWeight: 700 }}>اسم المستخدم *
            <input required autoComplete="username" value={username} onChange={e => setUsername(e.target.value)} style={{ padding: 11, border: "1px solid #cbd5e1", borderRadius: 9, font: "inherit" }} />
          </label>
        </div>
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(220px,1fr))", gap: 12 }}>
          <label style={{ display: "grid", gap: 6, color: "#24324a", fontWeight: 700 }}>كلمة المرور * (8 أحرف على الأقل)
            <input required type="password" minLength={8} autoComplete="new-password" value={password} onChange={e => setPassword(e.target.value)} style={{ padding: 11, border: "1px solid #cbd5e1", borderRadius: 9, font: "inherit" }} />
          </label>
          <label style={{ display: "grid", gap: 6, color: "#24324a", fontWeight: 700 }}>تأكيد كلمة المرور *
            <input required type="password" autoComplete="new-password" value={passwordConfirm} onChange={e => setPasswordConfirm(e.target.value)} style={{ padding: 11, border: "1px solid #cbd5e1", borderRadius: 9, font: "inherit" }} />
          </label>
        </div>
        {password.length > 0 && password.length < 8 && <div role="alert" style={{ color: "#b91c1c", background: "#fef2f2", padding: 10, borderRadius: 9 }}>كلمة المرور يجب ألا تقل عن 8 أحرف.</div>}
        {passwordConfirm.length > 0 && password !== passwordConfirm && <div role="alert" style={{ color: "#b91c1c", background: "#fef2f2", padding: 10, borderRadius: 9 }}>تأكيد كلمة المرور غير مطابق. اكتب نفس كلمة المرور في الحقلين.</div>}
        {error && <div role="alert" style={{ color: "#b91c1c", background: "#fef2f2", padding: 12, borderRadius: 9 }}>{error}</div>}
        <button type="submit" disabled={busy || !companyName.trim() || !firstName.trim() || !username.trim() || password.length < 8 || password !== passwordConfirm} style={{ padding: 14, border: 0, borderRadius: 10, color: "#fff", background: busy ? "#64748b" : "#176b57", font: "inherit", fontWeight: 800, cursor: busy ? "wait" : "pointer" }}>
          {busy ? "جارٍ إعداد البرنامج..." : "إنشاء الشركة وحساب المدير والبدء"}
        </button>
        <small style={{ textAlign: "center", color: "#94a3b8" }}>يتم إنشاء مدير النظام مرة واحدة فقط، ولا يمكن إعادة فتح الإعداد الأول بعد الإنشاء.</small>
      </form>
    </main>
  );
}

function LoginScreen({ onLogin }: { onLogin: () => void }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const ensureCsrf = async () => {
    await fetch("/api/auth/csrf/", { credentials: "same-origin" });
    return readCsrfToken();
  };

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const token = await ensureCsrf();
      const response = await fetch("/api/auth/login/", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json", "X-CSRFToken": token },
        body: JSON.stringify({ username: username.trim(), password }),
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(data.error || "تعذر تسجيل الدخول. راجع اسم المستخدم وكلمة المرور.");
      setPassword("");
      onLogin();
    } catch (err) {
      setError(err instanceof Error ? err.message : "حدث خطأ أثناء تسجيل الدخول.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="auth-screen" style={{ minHeight: "100vh", display: "grid", placeItems: "center", padding: 24, background: "linear-gradient(135deg,#101b32,#172b49)", direction: "rtl" }}>
      <form className="auth-card" onSubmit={submit} style={{ width: "min(100%,420px)", padding: 32, borderRadius: 20, background: "#fff", boxShadow: "0 24px 70px #0005", display: "grid", gap: 16 }}>
        <div style={{ textAlign: "center", marginBottom: 8 }}>
          <div style={{ fontSize: 13, fontWeight: 800, letterSpacing: 2, color: "#64748b" }}>ALI HANY TECHNOLOGY</div>
          <h1 style={{ margin: "10px 0 6px", color: "#14213d", fontSize: 27 }}>AHT Trading</h1>
          <p style={{ margin: 0, color: "#64748b" }}>سجّل الدخول للمتابعة إلى نظام إدارة المرتجعات</p>
        </div>
        <label style={{ display: "grid", gap: 7, color: "#24324a", fontWeight: 700 }}>
          اسم المستخدم
          <input autoComplete="username" required value={username} onChange={(event) => setUsername(event.target.value)} style={{ padding: 13, border: "1px solid #cbd5e1", borderRadius: 10, font: "inherit" }} />
        </label>
        <label style={{ display: "grid", gap: 7, color: "#24324a", fontWeight: 700 }}>
          كلمة المرور
          <input type="password" autoComplete="current-password" required value={password} onChange={(event) => setPassword(event.target.value)} style={{ padding: 13, border: "1px solid #cbd5e1", borderRadius: 10, font: "inherit" }} />
        </label>
        {error && <div role="alert" style={{ color: "#b91c1c", background: "#fef2f2", padding: 12, borderRadius: 9 }}>{error}</div>}
        <button type="submit" disabled={busy || !username.trim() || !password} style={{ padding: 14, border: 0, borderRadius: 10, color: "#fff", background: busy ? "#64748b" : "#176b57", font: "inherit", fontWeight: 800, cursor: busy ? "wait" : "pointer" }}>
          {busy ? "جارٍ تسجيل الدخول..." : "تسجيل الدخول"}
        </button>
        <small style={{ textAlign: "center", color: "#94a3b8" }}>نسخة محلية · اتصال آمن بجلسة المستخدم</small>
      </form>
    </main>
  );
}

export default function App() {
  useEffect(() => { applyTheme(readTheme()); }, []);
  const [authenticated, setAuthenticated] = useState<boolean | null>(null);
  const [isSuperuser, setIsSuperuser] = useState(false);
  const [permissions, setPermissions] = useState<string[]>([]);
  const [currentUser, setCurrentUser] = useState<{ username: string; first_name?: string; last_name?: string } | null>(null);
  const [headerNow, setHeaderNow] = useState(() => new Date());
  useEffect(() => {
    const timer = window.setInterval(() => setHeaderNow(new Date()), 60_000);
    return () => window.clearInterval(timer);
  }, []);
  const [setupRequired, setSetupRequired] = useState<boolean | null>(null);
  const checkSession = useCallback(async () => {
    try {
      await fetch("/api/auth/csrf/", { credentials: "same-origin" });
      const setupResponse = await fetch("/api/auth/setup-status/", { credentials: "same-origin" });
      if (!setupResponse.ok) throw new Error("تعذر التحقق من حالة إعداد البرنامج.");
      const setupData = await setupResponse.json();
      setSetupRequired(Boolean(setupData.setup_required));
      if (setupData.setup_required) {
        setAuthenticated(false);
        return;
      }
      const response = await fetch("/api/auth/me/", { credentials: "same-origin" });
      const sessionData = await response.json().catch(() => ({}));
      setCurrentUser(sessionData.user ? { username: String(sessionData.user.username || ""), first_name: String(sessionData.user.first_name || ""), last_name: String(sessionData.user.last_name || "") } : null);
      setIsSuperuser(Boolean(sessionData.user?.is_superuser));
      setPermissions(Array.isArray(sessionData.user?.permissions) ? sessionData.user.permissions : []);
      setAuthenticated(response.ok);
    } catch {
      setSetupRequired(false);
      setPermissions([]);
      setCurrentUser(null);
      setIsSuperuser(false);
      setAuthenticated(false);
    }
  }, []);

  useEffect(() => { void checkSession(); }, [checkSession]);

  if (authenticated === null || setupRequired === null) {
    return <main className="auth-screen" style={{ minHeight: "100vh", display: "grid", placeItems: "center", color: "#64748b" }}>جارٍ التحقق من حالة البرنامج...</main>;
  }
  if (setupRequired) return <InitialSetupScreen onComplete={() => { setSetupRequired(false); setIsSuperuser(true); setPermissions([]); setAuthenticated(true); }} />;
  if (!authenticated) return <LoginScreen onLogin={() => { void checkSession(); }} />;
  const headerUserName = [currentUser?.first_name, currentUser?.last_name].filter(Boolean).join(" ") || currentUser?.username || "مستخدم";
  const headerDate = new Intl.DateTimeFormat("ar-EG", { weekday: "long", day: "numeric", month: "long", year: "numeric" }).format(headerNow);

  return (
    <>
      <div className="session-bar">
        <div style={{ display: "flex", alignItems: "center", flexWrap: "wrap", gap: "8px 22px", minWidth: 0 }}>
          <span style={{ fontSize: 13, display: "inline-flex", alignItems: "center", gap: 7 }}><strong>المستخدم:</strong> {headerUserName}</span>
          <span style={{ fontSize: 13, display: "inline-flex", alignItems: "center", gap: 7 }}><strong>التاريخ:</strong> {headerDate}</span>
        </div>
        <button onClick={async () => {
          const token = readCsrfToken();
          const response = await fetch("/api/auth/logout/", { method: "POST", credentials: "same-origin", headers: { "X-CSRFToken": token } });
          if (response.ok) setAuthenticated(false);
        }} style={{ padding: "7px 14px", border: "1px solid #ffffff66", borderRadius: 8, color: "#fff", background: "transparent", cursor: "pointer" }}>تسجيل الخروج</button>
      </div>
      <DashboardApp isSuperuser={isSuperuser} permissions={permissions} />
      <AIAssistant />
    </>
  );
}
