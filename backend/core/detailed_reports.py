from django.core.exceptions import ValidationError
from django.db import connection
from rest_framework.response import Response
from rest_framework.views import APIView

from .api import _error, _query_date, _query_int
from .models import ReturnHeader, ReturnLine
from .permissions import RMSRolePermission


class DetailedReturnsReportAPIView(APIView):
    permission_classes = [RMSRolePermission]

    def get(self, request):
        try:
            mode = request.query_params.get("mode", "inspection")
            if mode not in ("inspection", "consumption", "settlement", "supplier-origin", "invoice-exchange"):
                return _error("نوع التقرير غير صحيح.")
            start = _query_date(request, "date_from")
            end = _query_date(request, "date_to")
            branch = _query_int(request, "branch_id")
            if start and end and start > end:
                return _error("تاريخ البداية يجب ألا يتجاوز تاريخ النهاية.")
            headers = ReturnHeader.objects.all()
            if start:
                headers = headers.filter(request_date__gte=start)
            if end:
                headers = headers.filter(request_date__lte=end)
            if branch:
                headers = headers.filter(branch_id=branch)

            if mode == "settlement":
                headers = headers.filter(return_type="sales", status="posted")
                with connection.cursor() as cursor:
                    cursor.execute("""
                        SELECT h.return_no, h.request_date, c.name, b.name,
                               COALESCE(SUM(rc.customer_due), 0),
                               COALESCE(rs.voucher_no, ''), COALESCE(rs.cash_amount, 0),
                               COALESCE(rs.goods_amount, 0),
                               COALESCE(rs.remaining_credit, SUM(rc.customer_due), 0),
                               CASE
                                 WHEN rs.id IS NULL THEN 'لم تتم التسوية'
                                 WHEN rs.status = 'reversed' THEN 'معكوسة'
                                 WHEN rs.remaining_credit > 0 THEN 'تسوية جزئية'
                                 ELSE 'تمت التسوية'
                               END
                        FROM return_headers h
                        JOIN customers c ON c.id=h.customer_id
                        JOIN branches b ON b.id=h.branch_id
                        LEFT JOIN return_lines l ON l.return_id=h.id
                        LEFT JOIN return_calculations rc ON rc.return_line_id=l.id
                        LEFT JOIN return_settlements rs ON rs.return_id=h.id
                        WHERE h.id IN (SELECT id FROM return_headers WHERE return_type='sales' AND status='posted'
                            AND (%s::date IS NULL OR request_date >= %s)
                            AND (%s::date IS NULL OR request_date <= %s)
                            AND (%s::bigint IS NULL OR branch_id = %s))
                        GROUP BY h.id, c.name, b.name, rs.id
                        ORDER BY h.request_date DESC, h.id DESC LIMIT 1001
                    """, [start, start, end, end, branch, branch])
                    data = cursor.fetchall()
                columns = ["رقم المرتجع", "تاريخ الطلب", "العميل", "الفرع", "الاستحقاق", "سند التسوية", "نقدية", "بضاعة", "المتبقي من الاستحقاق", "حالة التسوية"]
                rows = [list(row) for row in data]
            elif mode == "invoice-exchange":
                with connection.cursor() as cursor:
                    cursor.execute("""
                        SELECT e.voucher_no, COALESCE(si.invoice_date, pi.invoice_date, e.created_at::date),
                               CASE WHEN e.invoice_type='sales' THEN 'مبيعات' ELSE 'مشتريات' END,
                               COALESCE(si.invoice_no, pi.invoice_no),
                               COALESCE(c.name, s.name), b.name,
                               e.total_amount, e.cash_amount, e.goods_amount,
                               CASE WHEN e.status='posted' THEN 'مرحّلة' ELSE 'معكوسة' END,
                               COALESCE(ps.voucher_no, ''),
                               CASE WHEN e.cash_amount=0 THEN 'بدون جزء نقدي'
                                    WHEN ps.status='posted' THEN 'مرحّل'
                                    WHEN ps.status='reversed' THEN 'معكوس'
                                    ELSE 'غير مكتمل' END
                        FROM invoice_exchange_settlements e
                        LEFT JOIN sales_invoices si ON si.id=e.sales_invoice_id
                        LEFT JOIN purchase_invoices pi ON pi.id=e.purchase_invoice_id
                        LEFT JOIN customers c ON c.id=e.customer_id
                        LEFT JOIN suppliers s ON s.id=e.supplier_id
                        JOIN branches b ON b.id=COALESCE(si.branch_id, pi.branch_id)
                        LEFT JOIN party_settlements ps ON ps.id=e.cash_settlement_id
                        WHERE (%s::date IS NULL OR COALESCE(si.invoice_date, pi.invoice_date, e.created_at::date) >= %s)
                          AND (%s::date IS NULL OR COALESCE(si.invoice_date, pi.invoice_date, e.created_at::date) <= %s)
                          AND (%s::bigint IS NULL OR b.id=%s)
                        ORDER BY e.created_at DESC, e.id DESC LIMIT 1001
                    """, [start, start, end, end, branch, branch])
                    data = cursor.fetchall()
                columns = ["رقم مستند المقايضة", "تاريخ المقايضة", "نوع الفاتورة",
                           "رقم الفاتورة", "العميل أو المورد", "الفرع", "إجمالي المقايضة",
                           "نقدية", "بضاعة", "حالة المقايضة", "سند الجزء النقدي", "حالة السند النقدي"]
                rows = [list(row) for row in data]
            else:
                lines = ReturnLine.objects.filter(return_header__in=headers).select_related(
                    "return_header__customer", "return_header__supplier", "return_header__branch",
                    "item", "calculation", "source_customer_return_line__return_header__customer"
                )
                if mode == "consumption":
                    lines = lines.filter(return_header__return_type="sales", calculation__isnull=False)
                if mode == "supplier-origin":
                    lines = lines.filter(return_header__return_type="purchase", source_customer_return_line__isnull=False)
                data = list(lines.order_by("-return_header__request_date", "-return_header_id", "id")[:1001])
                columns = ["رقم المرتجع", "تاريخ الطلب", "النوع", "الحالة", "الطرف", "الفرع", "كود الصنف", "الصنف", "المطلوب", "المقبول", "المرفوض", "سبب الرفض", "إجمالي المقبول", "الاستهلاك", "صافي المستحق", "مرتجع العميل المصدر"]
                rows = []
                for line in data:
                    h = line.return_header
                    calc = getattr(line, "calculation", None)
                    source = line.source_customer_return_line
                    rows.append([
                        h.return_no, h.request_date, "عملاء" if h.return_type == "sales" else "موردين",
                        h.get_status_display(), (h.customer or h.supplier).name, h.branch.name,
                        line.item.code, line.item.name, line.requested_quantity, line.accepted_quantity,
                        line.rejected_quantity, line.rejection_reason or "",
                        calc.accepted_gross if calc else "", calc.consumption_amount if calc else "",
                        calc.customer_due if calc else "", source.return_header.return_no if source else "",
                    ])
                if mode == "consumption":
                    columns = ["رقم المرتجع", "تاريخ الطلب", "العميل", "الفرع", "كود الصنف", "الصنف", "الكمية المقبولة", "عمر الفاتورة بالأشهر", "نوع الاستهلاك", "النسبة أو قيمة الوحدة", "إجمالي المقبول", "قيمة الاستهلاك", "صافي المستحق", "سبب الاستهلاك اليدوي"]
                    rows = [[line.return_header.return_no, line.return_header.request_date, line.return_header.customer.name,
                             line.return_header.branch.name, line.item.code, line.item.name, line.accepted_quantity,
                             line.calculation.elapsed_months, line.calculation.consumption_type or "",
                             line.calculation.consumption_rate_or_unit, line.calculation.accepted_gross,
                             line.calculation.consumption_amount, line.calculation.customer_due,
                             line.calculation.manual_reason or ""] for line in data]
                if mode == "supplier-origin":
                    columns += ["العميل المصدر", "تاريخ مرتجع العميل", "إجمالي الكمية المقبولة في سطر مرتجع العميل"]
                    rows = [row + [line.source_customer_return_line.return_header.customer.name,
                                   line.source_customer_return_line.return_header.request_date,
                                   line.source_customer_return_line.accepted_quantity]
                            for row, line in zip(rows, data)]
            return Response({"columns": columns, "rows": [[str(value) for value in row] for row in rows[:1000]],
                             "truncated": len(rows) > 1000, "limit": 1000})
        except ValidationError as exc:
            return _error(getattr(exc, "message", str(exc)))
