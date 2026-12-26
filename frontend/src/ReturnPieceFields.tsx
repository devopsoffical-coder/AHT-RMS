export type PieceInput = { piece_code: string; production_date: string; supplier_id: string; source_customer_piece_id?: string };
export type PieceItem = { id: number; name: string; supplier_ids?: number[] };
export type PieceSupplier = { id: number; name: string };
export const emptyPiece = (): PieceInput => ({ piece_code: "", production_date: "", supplier_id: "" });

export default function ReturnPieceFields({ item, quantity, requestDate, pieces, onChange, suppliers, sourcePieces, requireSource }: {
  item?: PieceItem; quantity: string; requestDate: string; pieces?: PieceInput[]; onChange: (pieces: PieceInput[] | undefined) => void; suppliers: PieceSupplier[]; sourcePieces?: {id:number; piece_code:string}[]; requireSource?: boolean;
}) {
  const count = Number(quantity);
  const [year, month] = requestDate.split("-");
  const prefix = `${year?.slice(-2) || ""}-${month || ""}-`;
  const valid = Number.isInteger(count) && count > 0 && count <= 100;
  const enabled = valid;
  const supplierIds = item?.supplier_ids || [];
  const options = suppliers.filter(s => supplierIds.includes(s.id));
  const defaultSupplier = options.length === 1 ? String(options[0].id) : "";
  if (!item) return null;
  return <div className="return-piece-fields">
    {!valid && <p className="field-hint">أدخل كمية صحيحة من 1 إلى 100 لعرض بيانات القطع.</p>}
    {enabled && valid && <>
      <p className="field-hint">يُنشئ النظام كودًا تلقائيًا عند الحفظ إذا تركت الخانة فارغة. يمكنك إدخال آخر 6 أرقام لتخصيص الكود؛ ويجب أن يكون الكود فريدًا وبنفس شهر تاريخ المرتجع.</p>
      {Array.from({length: count}, (_,i) => pieces?.[i] || {...emptyPiece(), supplier_id: defaultSupplier}).map((piece,i) => <div className="form-grid" key={i} style={{gridTemplateColumns: `repeat(${(options.length > 0 ? 3 : 2) + (requireSource ? 1 : 0)}, minmax(0, 1fr))`}}>
        
        {requireSource && <label>قطعة مرتجع العميل الأصلية<select required value={piece.source_customer_piece_id || ""} onChange={e=>{const next=Array.from({length:count},(_,j)=>pieces?.[j] || {...emptyPiece(), supplier_id: defaultSupplier});next[i]={...piece,source_customer_piece_id:e.target.value};onChange(next);}}><option value="">اختر القطعة الأصلية</option>{(sourcePieces || []).map(source=><option key={source.id} value={source.id} disabled={pieces?.some((p,j)=>j!==i && p.source_customer_piece_id===String(source.id))}>{source.piece_code}</option>)}</select></label>}
        <label>القطعة {i+1} · كود القطعة — {prefix}<input inputMode="numeric" pattern="[0-9]{6}" value={piece.piece_code.startsWith(prefix) ? piece.piece_code.slice(6) : ""} placeholder="اتركه فارغًا للتوليد التلقائي" maxLength={6} onChange={e => {const next=Array.from({length:count},(_,j)=>pieces?.[j] || {...emptyPiece(), supplier_id: defaultSupplier});const suffix=e.target.value.replace(/[^0-9]/g,"").slice(0,6);next[i]={...piece,piece_code:suffix ? prefix+suffix : ""};onChange(next);}} onBlur={() => {const suffix=piece.piece_code.startsWith(prefix) ? piece.piece_code.slice(6) : "";if(suffix){const next=Array.from({length:count},(_,j)=>pieces?.[j] || {...emptyPiece(), supplier_id: defaultSupplier});next[i]={...piece,piece_code:prefix+suffix.padStart(6,"0")};onChange(next);}}}/></label>
        <label>تاريخ الإنتاج<input type="date" value={piece.production_date} onChange={e => {const next=Array.from({length:count},(_,j)=>pieces?.[j] || {...emptyPiece(), supplier_id: defaultSupplier});next[i]={...piece,production_date:e.target.value};onChange(next);}}/></label>
        {!requireSource && options.length > 0 && <label>الشركة<select value={piece.supplier_id || defaultSupplier} onChange={e => {const next=Array.from({length:count},(_,j)=>pieces?.[j] || {...emptyPiece(), supplier_id: defaultSupplier});next[i]={...piece,supplier_id:e.target.value};onChange(next);}}><option value="">اختر الشركة</option>{options.map(s=><option key={s.id} value={s.id}>{s.name}</option>)}</select></label>}
      </div>)}
    </>}
  </div>;
}
