import { useEffect, useState } from "react";
import { matchesSearch } from "./search";

type Result = { columns: string[]; rows: string[][]; truncated: boolean; limit: number };
type Mode = "inspection" | "consumption" | "settlement" | "supplier-origin" | "invoice-exchange";
const modes: { value: Mode; label: string }[] = [
  { value: "inspection", label: "الأصناف المقبولة والمرفوضة وأسباب الرفض" },
  { value: "consumption", label: "تفاصيل استهلاك مرتجعات العملاء" },
  { value: "settlement", label: "تسويات المرتجعات النقدية والبضاعة البديلة" },
  { value: "invoice-exchange", label: "مقايضات فواتير البيع والشراء (بضاعة + نقد)" },
  { value: "supplier-origin", label: "بضاعة مرتجعة من العملاء إلى الموردين" },
];
function exportCsv(result: Result, mode: Mode) {
  const escape = (v: string) => {
    const safe = /^[\s]*[=+@-]/.test(v) ? "'" + v : v;
    return '"' + safe.replace(/"/g, '""') + '"';
  };
  const csv = [result.columns, ...result.rows].map(row => row.map(escape).join(",")).join("\r\n");
  const url = URL.createObjectURL(new Blob(["\uFEFF", csv], { type: "text/csv;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url; link.download = "aht-rms-" + mode + ".csv"; link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
export default function DetailedReports({ from, to, branch }: { from: string; to: string; branch: string }) {
  const [mode, setMode] = useState<Mode>("inspection");
  const [result, setResult] = useState<Result | null>(null);
  const [query,setQuery] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    setResult(null); setError("");
    if (from > to) { setLoading(false); return; }
    setLoading(true);
    const q = new URLSearchParams({ mode, date_from: from, date_to: to });
    if (branch) q.set("branch_id", branch);
    fetch("/api/reports/returns/detailed/?" + q, { credentials: "same-origin", signal: controller.signal })
      .then(async response => {
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || "تعذر تحميل التقرير.");
        return data as Result;
      }).then(data => { if (!controller.signal.aborted) setResult(data); }).catch(e => { if (!controller.signal.aborted) setError(e instanceof Error ? e.message : "تعذر تحميل التقرير."); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [mode, from, to, branch]);
  return <div className="panel">
    <h3>التقارير التفصيلية</h3>
    <p className="muted">تعتمد تقارير المرتجعات على تاريخ طلب المرتجع، ويعتمد تقرير المقايضات على تاريخ تسجيل المقايضة. جميع التقارير تحترم الفرع المحدد أعلاه.</p>
    <div className="form-grid"><label>التقرير<select value={mode} onChange={e => setMode(e.target.value as Mode)}>{modes.map(m => <option key={m.value} value={m.value}>{m.label}</option>)}</select></label>
    <button type="button" className="secondary" disabled={!result?.rows.length} onClick={() => { if (result) exportCsv({...result,rows:result.rows.filter(row=>matchesSearch(row,query))}, mode); }}>تصدير CSV متوافق مع Excel</button></div>
    {loading && <p>جارٍ تحميل التقرير...</p>}
    {error && <p role="alert">{error}</p>}
    {result && <><p>الصفوف المعروضة: {result.rows.filter(row=>matchesSearch(row,query)).length}{result.truncated ? " — تم الوصول إلى الحد الأقصى 1000 صف، ضيّق الفترة لعرض الباقي." : ""}</p>
<input aria-label="بحث شامل" placeholder="بحث شامل..." value={query} onChange={e=>setQuery(e.target.value)}/>
      <div className="table-wrap"><table><thead><tr>{result.columns.map((c, i) => <th key={i}>{c}</th>)}</tr></thead><tbody>{result.rows.filter(row=>matchesSearch(row,query)).map((row, i) => <tr key={i}>{row.map((cell, j) => <td key={j}>{cell}</td>)}</tr>)}
      {!result.rows.filter(row=>matchesSearch(row,query)).length && <tr><td colSpan={result.columns.length} className="empty">لا توجد بيانات في الفترة المحددة.</td></tr>}</tbody></table></div></>}
  </div>;
}
