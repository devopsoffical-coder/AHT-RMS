export type PieceInput = { piece_code: string; production_date: string; supplier_id: string };
export type PieceItem = { id: number; name: string; consumption_date_basis?: string; supplier_ids?: number[] };
export type PieceSupplier = { id: number; name: string };
export const emptyPiece = (): PieceInput => ({ piece_code: "", production_date: "", supplier_id: "" });

export default function ReturnPieceFields({ item, quantity, requestDate, pieces, onChange, suppliers }: {
  item?: PieceItem; quantity: string; requestDate: string; pieces?: PieceInput[]; onChange: (pieces: PieceInput[] | undefined) => void; suppliers: PieceSupplier[];
}) {
  const count = Number(quantity);
  const [year, month] = requestDate.split("-");
  const prefix = `${year?.slice(-2) || ""}-${month || ""}-`;
  const valid = Number.isInteger(count) && count > 0 && count <= 100;
  const required = item?.consumption_date_basis === "production";
  const enabled = required || pieces !== undefined;
  const supplierIds = item?.supplier_ids || [];
  const options = suppliers.filter(s => supplierIds.includes(s.id));
  if (!item) return null;
  return <div className="return-piece-fields">
    <label><input type="checkbox" checked={enabled} disabled={required} onChange={e => onChange(e.target.checked ? Array.from({length: valid ? count : 0}, (_,i) => pieces?.[i] || emptyPiece()) : undefined)}/> تسجيل تفاصيل كل قطعة {required ? "(إجباري لحساب الاستهلاك من تاريخ الإنتاج)" : "(اختياري)"}</label>
    {enabled && !valid && <p role="alert">أدخل كمية صحيحة من 1 إلى 100 لتسجيل القطع.</p>}
    {enabled && valid && <>
      <p className="field-hint">يُنشئ النظام كودًا تلقائيًا عند الحفظ إذا تركت الخانة فارغة. يمكنك إدخال آخر 6 أرقام لتخصيص الكود؛ ويجب أن يكون الكود فريدًا وبنفس شهر تاريخ المرتجع.</p>
      {Array.from({length: count}, (_,i) => pieces?.[i] || emptyPiece()).map((piece,i) => <div className="form-grid" key={i} style={{gridTemplateColumns: options.length > 0 ? "repeat(3, minmax(0, 1fr))" : "repeat(2, minmax(0, 1fr))"}}>
        <strong style={{gridColumn: "1 / -1"}}>القطعة {i+1}</strong>
        <label>كود القطعة — {prefix}<input inputMode="numeric" pattern="[0-9]{6}" value={piece.piece_code.startsWith(prefix) ? piece.piece_code.slice(6) : ""} placeholder="اتركه فارغًا للتوليد التلقائي" maxLength={6} onChange={e => {const next=Array.from({length:count},(_,j)=>pieces?.[j] || emptyPiece());const suffix=e.target.value.replace(/[^0-9]/g,"").slice(0,6);next[i]={...piece,piece_code:suffix ? prefix+suffix : ""};onChange(next);}} onBlur={() => {const suffix=piece.piece_code.startsWith(prefix) ? piece.piece_code.slice(6) : "";if(suffix){const next=Array.from({length:count},(_,j)=>pieces?.[j] || emptyPiece());next[i]={...piece,piece_code:prefix+suffix.padStart(6,"0")};onChange(next);}}}/></label>
        <label>تاريخ الإنتاج<input type="date" required={required} value={piece.production_date} onChange={e => {const next=Array.from({length:count},(_,j)=>pieces?.[j] || emptyPiece());next[i]={...piece,production_date:e.target.value};onChange(next);}}/></label>
        {options.length > 0 && <label>الشركة<select value={piece.supplier_id} onChange={e => {const next=Array.from({length:count},(_,j)=>pieces?.[j] || emptyPiece());next[i]={...piece,supplier_id:e.target.value};onChange(next);}}><option value="">اختر الشركة</option>{options.map(s=><option key={s.id} value={s.id}>{s.name}</option>)}</select></label>}
      </div>)}
    </>}
  </div>;
}
