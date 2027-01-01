from datetime import date, timedelta
import hashlib
import re
import json
from decimal import Decimal, InvalidOperation
from uuid import uuid4

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction, models
from django.db.models import Q, Sum
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from .permissions import RMSRolePermission
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import (
    AuditLog, Branch, Customer, CustomerBalanceTransaction, CustomerCreditUsage, CustomerRefund, Item, ItemSupplierLink, ItemConsumptionRule, ItemConsumptionTier, ItemCategory, Unit, PurchaseInvoice,
    PurchaseInvoiceLine, ReturnCalculation, ReturnHeader, ReturnLine, ReturnPieceDetail, Supplier,
    SalesInvoice, SalesInvoiceLine, Warehouse,
)
from .services.invoices import post_invoice
from .services.returns import (
    _months_elapsed, money, supplier_source_quantity, available_supplier_source_pieces,
    approve_return, calculate_return, customer_available_credit,
    inspect_return_line, inspect_return_pieces, post_return, reverse_posted_return, refund_customer_credit, use_customer_credit,
    refund_supplier_credit, supplier_available_credit, use_supplier_credit,
    receive_supplier_credit_settlement,
)
from .services.return_settlements import create_return_settlement, get_return_settlement
from .services.return_corrections import correct_posted_return, correct_posted_return_piece_set
from .services.invoice_exchanges import create_invoice_exchange, reverse_invoice_exchange, list_invoice_exchanges
from .services.invoice_corrections import post_invoice_correction, preview_posted_invoice_correction


def _error(message, status=400):
    return Response({"error": str(message)}, status=status)

AUTO_NUMBERING = {
    "branches": ("BR", 30), "warehouses": ("WH", 30),
    "customers": ("CUS", 40), "suppliers": ("SUP", 40),
    "items": ("ITM", 50), "units": ("UNT", 20),
    "sales_invoice": ("SI", 50), "purchase_invoice": ("PI", 50),
    "sales_return": ("SR", 50), "purchase_return": ("PR", 50),
    "customer_refund": ("CRF", 50), "supplier_refund": ("SRF", 50),
    "customer_receipt": ("CR", 50), "supplier_payment": ("SP", 50),
    "financial_account": ("FA", 40),
}


def _next_document_number(sequence_key):
    prefix, _max_length = AUTO_NUMBERING[sequence_key]
    with connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO document_number_sequences (sequence_key, prefix, next_value)
            VALUES (%s, %s, 2)
            ON CONFLICT (sequence_key) DO UPDATE
              SET next_value = document_number_sequences.next_value + 1
            RETURNING prefix, next_value - 1
            """,
            [sequence_key, prefix],
        )
        stored_prefix, number = cursor.fetchone()
    return f"{stored_prefix}-{number:06d}"


def _decimal(value, field):
    try:
        result = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValidationError(f"قيمة {field} غير صحيحة.")
    if not result.is_finite():
        raise ValidationError(f"قيمة {field} غير صحيحة.")
    return result


def _validate_invoice_line_precision(quantity, price):
    if abs(quantity) >= Decimal("100000000000") or abs(price) >= Decimal("1000000000000"):
        raise ValidationError("الكمية أو السعر يتجاوز الحد المسموح به.")
    try:
        valid_precision = (
            quantity == quantity.quantize(Decimal("0.001"))
            and price == price.quantize(Decimal("0.01"))
        )
    except InvalidOperation:
        valid_precision = False
    if not valid_precision:
        raise ValidationError("الكمية تقبل 3 منازل عشرية والسعر منزلتين عشريتين فقط.")


def _positive_identifier(value, field):
    if isinstance(value, bool) or value is None:
        raise ValidationError(f"معرف {field} غير صحيح.")
    try:
        numeric = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValidationError(f"معرف {field} غير صحيح.")
    if not numeric.is_finite() or numeric <= 0 or numeric != numeric.to_integral_value():
        raise ValidationError(f"معرف {field} غير صحيح.")
    return int(numeric)


def _return_data(header):
    lines = []
    for line in header.lines.select_related("item").all().order_by("id"):
        calc = getattr(line, "calculation", None)
        source_invoice_line = None
        if line.original_invoice_line_id:
            source_model = SalesInvoiceLine if header.return_type == "sales" else PurchaseInvoiceLine
            source_invoice_line = source_model.objects.select_related("invoice").filter(pk=line.original_invoice_line_id).first()
        lines.append({
            "id": line.id, "item_id": line.item_id, "item_code": line.item.code,
            "item_name": line.item.name, "item_model": line.item.model, "source_line_id": line.original_invoice_line_id,
            "external_invoice_no": line.external_invoice_no or (source_invoice_line.invoice.invoice_no if source_invoice_line else None),
            "original_invoice_date": line.original_invoice_date.isoformat() if line.original_invoice_date else (source_invoice_line.invoice.invoice_date.isoformat() if source_invoice_line else None),
            "source_customer_return_line_id": line.source_customer_return_line_id,
            "source_invoice_id": source_invoice_line.invoice_id if source_invoice_line else None,
            "requested_quantity": str(line.requested_quantity),
            "accepted_quantity": str(line.accepted_quantity),
            "rejected_quantity": str(line.rejected_quantity),
            "original_unit_price": str(line.original_unit_price),
            "original_unit_cost": str(line.original_unit_cost) if line.original_unit_cost is not None else None,
            "rejection_reason": line.rejection_reason,
            "pieces": [{"id": p.id, "piece_code": p.piece_code, "source_customer_piece_id": p.source_customer_piece_id, "source_piece_code": p.source_customer_piece.piece_code if p.source_customer_piece_id else None, "production_date": p.production_date.isoformat() if p.production_date else None, "supplier_id": p.supplier_id, "supplier_name": p.supplier.name if p.supplier_id else None, "inspection_status": p.inspection_status, "rejection_reason": p.rejection_reason, "consumption_date_basis": p.consumption_date_basis or "invoice", "consumption_amount": str(p.consumption_amount) if p.consumption_amount is not None else None} for p in line.pieces.select_related("supplier", "source_customer_piece").all().order_by("id")],
            "calculation": None if calc is None else {
                "elapsed_months": calc.elapsed_months, "applied_tier": calc.applied_tier,
                "consumption_type": calc.consumption_type,
                "consumption_rate_or_unit": str(calc.consumption_rate_or_unit),
                "invoice_date_snapshot": calc.invoice_date_snapshot.isoformat(),
                "calculation_date": calc.calculation_date.isoformat(),
                "accepted_gross": str(calc.accepted_gross),
                "consumption_amount": str(calc.consumption_amount),
                "customer_due": str(calc.customer_due),
                "manual_reason": calc.manual_reason,
            },
        })
    return {
        "id": header.id, "return_no": header.return_no, "return_type": header.return_type,
        "status": header.status, "request_date": header.request_date.isoformat(),
        "notes": header.notes,
        "branch_id": header.branch_id, "warehouse_id": header.warehouse_id,
        "customer_id": header.customer_id, "supplier_id": header.supplier_id,
        "original_invoice_no": (
            header.original_sales_invoice.invoice_no if header.return_type == "sales" and header.original_sales_invoice_id
            else header.original_purchase_invoice.invoice_no if header.return_type == "purchase" and header.original_purchase_invoice_id
            else header.external_invoice_no or "بدون فاتورة"
        ),
        "original_invoice_date": (
            header.original_sales_invoice.invoice_date.isoformat() if header.return_type == "sales" and header.original_sales_invoice_id
            else header.original_purchase_invoice.invoice_date.isoformat() if header.return_type == "purchase" and header.original_purchase_invoice_id
            else header.original_invoice_date.isoformat() if header.original_invoice_date else None
        ),
        "no_invoice_reason": header.no_invoice_reason,
        "notes": header.notes, "posted_at": header.posted_at.isoformat() if header.posted_at else None,
        "lines": lines,
    }


class LookupAPIView(APIView):
    permission_classes = [RMSRolePermission]

    def get(self, request):
        kind = request.query_params.get("kind", "")
        if kind == "branches":
            rows = Branch.objects.filter(is_active=True).values("id", "code", "name")
        elif kind == "warehouses":
            rows = Warehouse.objects.filter(is_active=True).values("id", "branch_id", "code", "name")
        elif kind == "customers":
            rows = Customer.objects.filter(is_active=True).values("id", "code", "name", "phone")
        elif kind == "suppliers":
            rows = Supplier.objects.filter(is_active=True).values("id", "code", "name", "phone")
        elif kind == "customer-return-stock":
            warehouse_id = request.query_params.get("warehouse_id")
            supplier_id = request.query_params.get("supplier_id")
            if not warehouse_id:
                return Response([])
            sources = ReturnLine.objects.filter(return_header__return_type="sales", return_header__status="posted", return_header__warehouse_id=warehouse_id, accepted_quantity__gt=0).select_related("return_header", "item").order_by("id")
            rows = []
            for source in sources:
                if not supplier_id:
                    continue
                eligible = supplier_source_quantity(source, supplier_id)
                if not eligible:
                    continue
                used = ReturnLine.objects.filter(source_customer_return_line=source, return_header__status__in=["received","inspecting","calculated","approved","posted"], return_header__return_type="purchase", return_header__supplier_id=supplier_id).aggregate(total=Sum(models.F("requested_quantity") - models.F("rejected_quantity"), output_field=models.DecimalField()))["total"] or 0
                remaining = eligible - used
                available_pieces = list(available_supplier_source_pieces(source, supplier_id).values("id", "piece_code", "production_date"))
                remaining = min(remaining, Decimal(len(available_pieces)))
                if remaining > 0:
                    rows.append({"id": source.pk, "item_id": source.item_id, "return_no": source.return_header.return_no, "item_name": source.item.name, "available_quantity": str(remaining), "eligible_piece_codes": [piece["piece_code"] for piece in available_pieces], "available_pieces": available_pieces})
            return Response(rows)
        elif kind == "items":
            return Response([{"id": item.id, "code": item.code, "name": item.name, "model": item.model, "item_type": item.item_type, "unit_id": item.unit_id, "warranty_months": item.warranty_months, "default_sale_price": str(item.default_sale_price) if item.default_sale_price is not None else None, "default_cost_price": str(item.default_cost_price) if item.default_cost_price is not None else None, "supplier_ids": list(item.supplier_links.filter(is_active=True).values_list("supplier_id", flat=True))} for item in Item.objects.filter(is_active=True).prefetch_related("supplier_links")])
        else:
            return _error("نوع البيانات المطلوبة غير معروف.")
        return Response(list(rows))


class MasterDataAPIView(APIView):
    permission_classes = [RMSRolePermission]

    CONFIG = {
        "branches": (Branch, ("code", "name", "is_active"), ("name",)),
        "warehouses": (Warehouse, ("branch_id", "code", "name", "is_active"), ("branch_id", "name")),
        "customers": (Customer, ("code", "name", "phone", "address", "opening_balance", "is_active"), ("name",)),
        "suppliers": (Supplier, ("code", "name", "phone", "address", "is_active"), ("name",)),
        "items": (Item, ("code", "barcode", "model", "name", "item_type", "category_id", "unit_id", "is_active", "track_lot", "warranty_months", "default_sale_price", "default_cost_price"), ("name", "unit_id")),
        "categories": (ItemCategory, ("name",), ("name",)),
        "units": (Unit, ("code", "name"), ("name",)),
    }

    def _config(self, kind):
        config = self.CONFIG.get(kind)
        if not config:
            raise ValueError("نوع البيانات غير مدعوم.")
        return config

    def _serialize(self, kind, obj):
        if kind == "branches":
            return {"id": obj.pk, "code": obj.code, "name": obj.name, "is_active": obj.is_active}
        if kind == "warehouses":
            return {"id": obj.pk, "branch_id": obj.branch_id, "branch_name": obj.branch.name, "code": obj.code, "name": obj.name, "is_active": obj.is_active}
        if kind in ("customers", "suppliers"):
            return {"id": obj.pk, "code": obj.code, "name": obj.name, "phone": obj.phone, "address": obj.address, "opening_balance": str(getattr(obj, "opening_balance", 0)), "is_active": obj.is_active}
        if kind == "items":
            return {"id": obj.pk, "code": obj.code, "barcode": obj.barcode, "model": obj.model, "name": obj.name, "item_type": obj.item_type, "category_id": obj.category_id, "category_name": obj.category.name if obj.category_id else "", "unit_id": obj.unit_id, "unit_name": obj.unit.name, "is_active": obj.is_active, "track_lot": obj.track_lot, "warranty_months": obj.warranty_months, "default_sale_price": str(obj.default_sale_price) if obj.default_sale_price is not None else None, "default_cost_price": str(obj.default_cost_price) if obj.default_cost_price is not None else None, "supplier_ids": list(obj.supplier_links.filter(is_active=True).values_list("supplier_id", flat=True))}
        if kind == "categories":
            return {"id": obj.pk, "name": obj.name}
        return {"id": obj.pk, "code": obj.code, "name": obj.name}

    def _item_details(self, data, values):
        for key in ("default_sale_price", "default_cost_price"):
            if key in values:
                raw = values[key]
                values[key] = None if raw in (None, "") else _decimal(raw, "السعر")
                if values[key] is not None and (values[key] < 0 or values[key].as_tuple().exponent < -4):
                    raise ValueError("السعر يجب أن يكون غير سالب وبحد أقصى 4 منازل عشرية.")
        if "category_id" in values and values["category_id"] in (None, ""):
            values["category_id"] = None
        if "item_type" in values:
            if not isinstance(values["item_type"], str) or len(values["item_type"].strip()) > 100:
                raise ValueError("النوع يجب أن يكون نصًا لا يتجاوز 100 حرف.")
            values["item_type"] = values["item_type"].strip()
        if "model" in values:
            if values["model"] is None:
                values["model"] = ""
            elif not isinstance(values["model"], str):
                raise ValueError("الطراز يجب أن يكون نصًا لا يتجاوز 100 حرف.")
            values["model"] = values["model"].strip()
            if len(values["model"]) > 100:
                raise ValueError("الطراز يجب ألا يتجاوز 100 حرف.")
        if "warranty_months" in values:
            raw = values["warranty_months"]
            if raw in (None, ""): values["warranty_months"] = None
            else:
                if isinstance(raw, bool) or not str(raw).isdigit() or not 1 <= int(raw) <= 36:
                    raise ValueError("مدة الضمان يجب أن تكون من 1 إلى 36 شهرًا.")
                values["warranty_months"] = int(raw)
        if "supplier_ids" not in data: return None
        ids = data["supplier_ids"]
        if not isinstance(ids, list) or any(isinstance(x, bool) or not str(x).isdigit() for x in ids):
            raise ValueError("قائمة الموردين غير صحيحة.")
        ids = list(dict.fromkeys(int(x) for x in ids))
        if Supplier.objects.filter(pk__in=ids, is_active=True).count() != len(ids):
            raise ValueError("أحد الموردين غير موجود أو غير نشط.")
        return ids

    def _save_item_suppliers(self, item, ids):
        if ids is None: return
        item.supplier_links.exclude(supplier_id__in=ids).update(is_active=False, is_preferred=False)
        for supplier_id in ids:
            ItemSupplierLink.objects.update_or_create(item=item, supplier_id=supplier_id, defaults={"is_active": True})

    def _ensure_item_consumption_rule(self, item):
        # Never overwrite configured tiers or create a second active rule.
        if not item.warranty_months:
            return
        rule = ItemConsumptionRule.objects.select_for_update().filter(
            item=item, is_active=True
        ).first()
        if rule is None:
            rule = ItemConsumptionRule.objects.create(
                item=item, effective_from=timezone.localdate(), after_month_12_mode="manual"
            )
        existing = set(rule.tiers.values_list("month_number", flat=True))
        ItemConsumptionTier.objects.bulk_create([
            ItemConsumptionTier(rule=rule, month_number=month, value_type="percent", value=0)
            for month in range(1, min(item.warranty_months, 12) + 1)
            if month not in existing
        ])

    def get(self, request, kind):
        try:
            model, fields, required = self._config(kind)
            rows = model.objects.all()
            if kind in ("branches", "warehouses", "customers", "suppliers", "items") and request.query_params.get("include_inactive") != "1":
                rows = rows.filter(is_active=True)
            if kind == "warehouses" and request.query_params.get("branch_id"):
                rows = rows.filter(branch_id=request.query_params["branch_id"])
            if kind == "items" and request.query_params.get("search"):
                term = request.query_params["search"].strip()
                rows = rows.filter(models.Q(code__icontains=term) | models.Q(name__icontains=term) | models.Q(barcode__icontains=term) | models.Q(model__icontains=term))
            if kind == "warehouses":
                rows = rows.select_related("branch")
            if kind == "items":
                rows = rows.select_related("category", "unit")
            return Response([self._serialize(kind, obj) for obj in rows.order_by("id")[:500]])
        except ValueError as exc:
            return _error(str(exc))

    @transaction.atomic
    def post(self, request, kind):
        try:
            model, fields, required = self._config(kind)
            data = request.data
            if not isinstance(data, dict):
                return _error("بيانات الحفظ غير صحيحة.")
            missing = [field for field in required if data.get(field) in (None, "")]
            if missing:
                return _error("الحقول المطلوبة: " + ", ".join(missing))
            values = {field: data[field] for field in fields if field in data}
            supplier_ids = self._item_details(data, values) if kind == "items" else None
            code_field = "code" if "code" in fields else None
            if code_field and not str(values.get(code_field, "")).strip():
                values[code_field] = _next_document_number(kind)
            if kind == "warehouses":
                get_object_or_404(Branch, pk=values["branch_id"], is_active=True)
            if kind == "items":
                get_object_or_404(Unit, pk=values["unit_id"])
                if values.get("category_id"):
                    get_object_or_404(ItemCategory, pk=values["category_id"])
            if "opening_balance" in values:
                values["opening_balance"] = _decimal(values["opening_balance"], "الرصيد الافتتاحي")
                if values["opening_balance"] < 0:
                    return _error("الرصيد الافتتاحي لا يمكن أن يكون سالبًا.")
            obj = model.objects.create(**values)
            if kind == "items":
                self._save_item_suppliers(obj, supplier_ids)
                self._ensure_item_consumption_rule(obj)
            audit_values = {k: str(v) for k, v in values.items()}
            if kind == "items" and supplier_ids is not None:
                audit_values["supplier_ids"] = supplier_ids
            AuditLog.objects.create(entity_type=kind, entity_id=obj.pk, action="created", details={"values": audit_values})
            return Response(self._serialize(kind, obj), status=201)
        except (ValueError, TypeError, ValidationError, IntegrityError) as exc:
            transaction.set_rollback(True)
            return _error(getattr(exc, "message", "تعذر حفظ البيانات. تأكد من عدم تكرار الكود أو الاسم وصحة العلاقات."))

    @transaction.atomic
    def patch(self, request, kind, object_id):
        try:
            model, fields, required = self._config(kind)
            obj = get_object_or_404(model.objects.select_for_update(), pk=object_id)
            values = {field: request.data[field] for field in fields if field in request.data}
            if not values and not (kind == "items" and "supplier_ids" in request.data):
                return _error("لا توجد تغييرات لحفظها.")
            supplier_ids = self._item_details(request.data, values) if kind == "items" else None
            if kind == "warehouses" and "branch_id" in values:
                get_object_or_404(Branch, pk=values["branch_id"], is_active=True)
            if kind == "items":
                if "unit_id" in values: get_object_or_404(Unit, pk=values["unit_id"])
                if values.get("category_id"): get_object_or_404(ItemCategory, pk=values["category_id"])
            if "opening_balance" in values:
                values["opening_balance"] = _decimal(values["opening_balance"], "الرصيد الافتتاحي")
                if values["opening_balance"] < 0: return _error("الرصيد الافتتاحي لا يمكن أن يكون سالبًا.")
            for field, value in values.items():
                setattr(obj, field, value)
            if values: obj.save(update_fields=list(values.keys()))
            if kind == "items":
                self._save_item_suppliers(obj, supplier_ids)
                self._ensure_item_consumption_rule(obj)
            changed_fields = list(values.keys())
            if kind == "items" and "supplier_ids" in request.data:
                changed_fields.append("supplier_ids")
            AuditLog.objects.create(entity_type=kind, entity_id=obj.pk, action="updated", details={"fields": changed_fields})
            return Response(self._serialize(kind, obj))
        except (ValueError, TypeError, ValidationError, IntegrityError) as exc:
            transaction.set_rollback(True)
            return _error(getattr(exc, "message", "تعذر تعديل البيانات. راجع القيم المدخلة."))

    @transaction.atomic
    def delete(self, request, kind, object_id):
        try:
            model, fields, required = self._config(kind)
            if kind not in ("branches", "warehouses", "customers", "suppliers", "items"):
                return _error("هذا السجل لا يدعم الحذف؛ يمكن تعديل اسمه فقط.")
            obj = get_object_or_404(model.objects.select_for_update(), pk=object_id)
            obj.is_active = False
            obj.save(update_fields=["is_active"])
            AuditLog.objects.create(entity_type=kind, entity_id=obj.pk, action="deactivated", details={})
            return Response({"deactivated": True})
        except (ValueError, IntegrityError) as exc:
            transaction.set_rollback(True)
            return _error(getattr(exc, "message", "تعذر إيقاف السجل."))


class InvoiceManagementAPIView(APIView):
    permission_classes = [RMSRolePermission]

    def get(self, request):
        kind = request.query_params.get("type", "sales")
        if kind not in ("sales", "purchase"):
            return _error("نوع الفاتورة غير صحيح.")
        model = SalesInvoice if kind == "sales" else PurchaseInvoice
        rows = model.objects.select_related(
            "customer" if kind == "sales" else "supplier", "branch", "warehouse"
        ).order_by("-invoice_date", "-id")[:200]
        rows = list(rows)
        effective_totals = {}
        if rows:
            invoice_column = "sales_invoice_id" if kind == "sales" else "purchase_invoice_id"
            with connection.cursor() as cursor:
                cursor.execute(
                    f"""SELECT DISTINCT ON ({invoice_column}) {invoice_column}, new_total
                        FROM invoice_corrections
                        WHERE {invoice_column} = ANY(%s)
                        ORDER BY {invoice_column}, id DESC""",
                    [[invoice.pk for invoice in rows]],
                )
                effective_totals = dict(cursor.fetchall())
        result = []
        for invoice in rows:
            party = invoice.customer if kind == "sales" else invoice.supplier
            invoice_lines = invoice.lines.select_related("item").order_by("pk")
            result.append({
                "id": invoice.pk, "invoice_no": invoice.invoice_no,
                "invoice_type": kind, "invoice_date": invoice.invoice_date.isoformat(),
                "status": invoice.status, "party_name": party.name,
                "party_id": invoice.customer_id if kind == "sales" else invoice.supplier_id,
                "branch_id": invoice.branch_id,
                "warehouse_id": invoice.warehouse_id,
                "branch_name": invoice.branch.name,
                "total_amount": str(effective_totals.get(invoice.pk, invoice.total_amount)),
                "original_total_amount": str(invoice.total_amount),
                "line_count": invoice_lines.count(),
                "lines": [{
                    "item_id": line.item_id,
                    "quantity": str(line.quantity),
                    "price": str(line.unit_price if kind == "sales" else line.unit_cost),
                } for line in invoice_lines],
            })
        return Response(result)

    @transaction.atomic
    def put(self, request, invoice_type, invoice_id):
        if invoice_type not in ("sales", "purchase"):
            return _error("نوع الفاتورة غير صحيح.")
        model = SalesInvoice if invoice_type == "sales" else PurchaseInvoice
        line_model = SalesInvoiceLine if invoice_type == "sales" else PurchaseInvoiceLine
        party_field = "customer" if invoice_type == "sales" else "supplier"
        party_model = Customer if invoice_type == "sales" else Supplier
        price_key = "unit_price" if invoice_type == "sales" else "unit_cost"
        try:
            with transaction.atomic():
                invoice = get_object_or_404(model.objects.select_for_update(), pk=invoice_id)
                if invoice.status != "draft":
                    return _error("لا يمكن تعديل فاتورة إلا إذا كانت مسودة.", 409)
                data = request.data
                invoice_date = date.fromisoformat(str(data.get("invoice_date") or ""))
                branch = get_object_or_404(Branch, pk=data.get("branch_id"), is_active=True)
                party = get_object_or_404(party_model, pk=data.get("party_id"), is_active=True)
                warehouse = get_object_or_404(
                    Warehouse, pk=data.get("warehouse_id"), branch=branch, is_active=True
                )
                lines_data = data.get("lines")
                if not isinstance(lines_data, list) or not lines_data:
                    return _error("أضف صنفًا واحدًا على الأقل للفاتورة.")
                if any(not isinstance(entry, dict) for entry in lines_data):
                    return _error("بيانات أحد أصناف الفاتورة غير صحيحة.")
                prepared = []
                seen = set()
                total = Decimal("0")
                for entry in lines_data:
                    item_id = int(entry.get("item_id"))
                    if item_id in seen:
                        return _error("لا يمكن تكرار الصنف مرتين في الفاتورة نفسها.")
                    seen.add(item_id)
                    item = get_object_or_404(Item, pk=item_id, is_active=True)
                    quantity = _decimal(entry.get("quantity"), "الكمية")
                    price = _decimal(entry.get(price_key), "سعر الوحدة")
                    _validate_invoice_line_precision(quantity, price)
                    if quantity <= 0 or price < 0:
                        return _error("الكمية يجب أن تكون أكبر من صفر والسعر لا يقل عن صفر.")
                    total += quantity * price
                    prepared.append((item, quantity, price))
                setattr(invoice, party_field, party)
                invoice.branch = branch
                invoice.warehouse = warehouse
                invoice.invoice_date = invoice_date
                invoice.total_amount = total
                if invoice_type == "sales":
                    currency_code = str(data.get("currency_code") or invoice.currency_code or "EGP").upper()
                    if len(currency_code) != 3:
                        return _error("رمز العملة يجب أن يتكون من 3 أحرف.")
                    invoice.currency_code = currency_code
                invoice.save()
                line_model.objects.filter(invoice=invoice).delete()
                for item, quantity, price in prepared:
                    values = {"invoice": invoice, "item": item, "quantity": quantity, price_key: price}
                    line_model.objects.create(**values)
                AuditLog.objects.create(
                    entity_type=f"{invoice_type}_invoice", entity_id=invoice.pk,
                    action="draft_updated",
                    details={"invoice_no": invoice.invoice_no, "line_count": len(prepared), "total": str(total)},
                )
                return Response({
                    "id": invoice.pk, "invoice_no": invoice.invoice_no,
                    "invoice_type": invoice_type, "status": invoice.status,
                    "invoice_date": invoice.invoice_date.isoformat(),
                    "total_amount": str(invoice.total_amount), "line_count": len(prepared),
                })
        except (KeyError, TypeError, ValueError, ValidationError, IntegrityError) as exc:
            return _error(getattr(exc, "message", "راجع بيانات الفاتورة والأصناف والأسعار."))

    @transaction.atomic
    def post(self, request):
        data = request.data
        kind = str(data.get("invoice_type", ""))
        if kind not in ("sales", "purchase"):
            return _error("نوع الفاتورة يجب أن يكون مبيعات أو مشتريات.")
        try:
            invoice_date = date.fromisoformat(str(data.get("invoice_date") or date.today().isoformat()))
            branch = get_object_or_404(Branch, pk=data.get("branch_id"), is_active=True)
            lines_data = data.get("lines") or []
            if not isinstance(lines_data, list) or not lines_data:
                return _error("أضف صنفًا واحدًا على الأقل للفاتورة.")
            if any(not isinstance(entry, dict) for entry in lines_data):
                return _error("بيانات أحد أصناف الفاتورة غير صحيحة.")
            if kind == "sales":
                party = get_object_or_404(Customer, pk=data.get("customer_id"), is_active=True)
                model, line_model = SalesInvoice, SalesInvoiceLine
                number_key, party_field = "sales_invoice", "customer"
                price_key = "unit_price"
            else:
                party = get_object_or_404(Supplier, pk=data.get("supplier_id"), is_active=True)
                model, line_model = PurchaseInvoice, PurchaseInvoiceLine
                number_key, party_field = "purchase_invoice", "supplier"
                price_key = "unit_cost"
            warehouse = get_object_or_404(
                Warehouse, pk=data.get("warehouse_id"), branch=branch, is_active=True
            )
            prepared = []
            total = Decimal("0")
            seen = set()
            for entry in lines_data:
                item_id = int(entry.get("item_id"))
                if item_id in seen:
                    return _error("لا يمكن تكرار الصنف مرتين في الفاتورة نفسها.")
                seen.add(item_id)
                item = get_object_or_404(Item, pk=item_id, is_active=True)
                quantity = _decimal(entry.get("quantity"), "الكمية")
                price = _decimal(entry.get(price_key), "سعر الوحدة")
                _validate_invoice_line_precision(quantity, price)
                if quantity <= 0 or price < 0:
                    return _error("الكمية يجب أن تكون أكبر من صفر والسعر لا يقل عن صفر.")
                total += quantity * price
                prepared.append((item, quantity, price))
            values = {
                "invoice_no": _next_document_number(number_key),
                "branch": branch, "invoice_date": invoice_date,
                "status": "draft", "total_amount": total,
                party_field: party,
            }
            values["warehouse"] = warehouse
            if kind == "sales":
                values["currency_code"] = str(data.get("currency_code") or "EGP").upper()
                if len(values["currency_code"]) != 3:
                    return _error("رمز العملة يجب أن يتكون من 3 أحرف.")
            invoice = model.objects.create(**values)
            for item, quantity, price in prepared:
                line_values = {"invoice": invoice, "item": item, "quantity": quantity}
                line_values["unit_price" if kind == "sales" else "unit_cost"] = price
                line_model.objects.create(**line_values)
            AuditLog.objects.create(
                entity_type=f"{kind}_invoice", entity_id=invoice.pk,
                action="draft_created",
                details={"invoice_no": invoice.invoice_no, "line_count": len(prepared), "total": str(total)},
            )
            return Response({
                "id": invoice.pk, "invoice_no": invoice.invoice_no,
                "invoice_type": kind, "status": invoice.status,
                "invoice_date": invoice.invoice_date.isoformat(),
                "total_amount": str(invoice.total_amount), "line_count": len(prepared),
            }, status=201)
        except (KeyError, TypeError, ValueError, ValidationError, IntegrityError) as exc:
            return _error(getattr(exc, "message", "راجع بيانات الفاتورة والأصناف والأسعار."))


class InvoiceCorrectionPreviewAPIView(APIView):
    """Read-only validation and impact preview for a posted invoice correction."""
    permission_classes = [RMSRolePermission]

    def get(self, request, invoice_type, invoice_id):
        if invoice_type not in ("sales", "purchase"):
            return _error("نوع الفاتورة غير صحيح.")
        model = SalesInvoiceLine if invoice_type == "sales" else PurchaseInvoiceLine
        column = "sales_invoice_id" if invoice_type == "sales" else "purchase_invoice_id"
        line_column = "sales_line_id" if invoice_type == "sales" else "purchase_line_id"
        price = "unit_price" if invoice_type == "sales" else "unit_cost"
        rows = list(model.objects.filter(invoice_id=invoice_id).select_related("item").order_by("pk"))
        with connection.cursor() as cursor:
            cursor.execute(
                f"SELECT id, reason, old_total, new_total, created_at FROM invoice_corrections "
                f"WHERE {column}=%s ORDER BY id DESC LIMIT 50", [invoice_id],
            )
            headers = cursor.fetchall()
            latest = headers[0] if headers else None
            effective = {}
            if latest:
                cursor.execute(f"SELECT {line_column},new_quantity,new_unit_price FROM invoice_correction_lines WHERE correction_id=%s", [latest[0]])
                effective = {r[0]: (r[1],r[2]) for r in cursor.fetchall()}
        lines = [{"line_id": row.pk, "quantity": str(effective.get(row.pk,(row.quantity,getattr(row,price)))[0]), price: str(effective.get(row.pk,(row.quantity,getattr(row,price)))[1])} for row in rows]
        try:
            result = preview_posted_invoice_correction(invoice_type=invoice_type, invoice_id=invoice_id, lines=lines, reason="تحميل بيانات الفاتورة")
        except (TypeError, ValueError, ValidationError) as exc:
            return _error(getattr(exc,"message",str(exc)))
        history = {h[0]: {"id": h[0], "reason": h[1], "old_total": str(h[2]),
                            "new_total": str(h[3]), "created_at": h[4], "lines": []} for h in headers}
        if history:
            names = {row.pk: row.item.name for row in rows}
            with connection.cursor() as cursor:
                cursor.execute(
                    f"SELECT correction_id, {line_column}, old_quantity, new_quantity, old_unit_price, new_unit_price "
                    f"FROM invoice_correction_lines WHERE correction_id=ANY(%s) ORDER BY correction_id DESC, id",
                    [list(history)],
                )
                for correction_id, line_id, old_qty, new_qty, old_price, new_price in cursor.fetchall():
                    if old_qty != new_qty or old_price != new_price:
                        history[correction_id]["lines"].append({
                            "line_id": line_id, "item_name": names.get(line_id, ""),
                            "old_quantity": str(old_qty), "new_quantity": str(new_qty),
                            "old_unit_price": str(old_price), "new_unit_price": str(new_price),
                        })
        result["history"] = list(history.values())
        result["history_limit"] = 50
        return Response(result)

    def post(self, request, invoice_type, invoice_id):
        try:
            result = preview_posted_invoice_correction(
                invoice_type=invoice_type,
                invoice_id=invoice_id,
                lines=request.data.get("lines"),
                reason=request.data.get("reason", ""),
            )
            return Response(result)
        except (TypeError, ValueError, ValidationError) as exc:
            return _error(getattr(exc, "message", str(exc)))


class InvoiceCorrectionPostingAPIView(APIView):
    permission_classes = [RMSRolePermission]

    def post(self, request, invoice_type, invoice_id):
        if "expected_version" not in request.data:
            return _error("إصدار المعاينة مطلوب.")
        try:
            result = post_invoice_correction(
                invoice_type=invoice_type, invoice_id=invoice_id,
                lines=request.data.get("lines"), reason=request.data.get("reason", ""),
                idempotency_key=request.data.get("idempotency_key"),
                expected_version=request.data.get("expected_version"),
            )
            return Response(result)
        except (TypeError, ValueError, ValidationError) as exc:
            return _error(getattr(exc, "message", str(exc)))


class InvoiceDraftActionAPIView(APIView):
    permission_classes = [RMSRolePermission]

    @transaction.atomic
    def post(self, request, invoice_type, invoice_id):
        if invoice_type not in ("sales", "purchase"):
            return _error("نوع الفاتورة غير صحيح.")
        model = SalesInvoice if invoice_type == "sales" else PurchaseInvoice
        invoice = get_object_or_404(model.objects.select_for_update(), pk=invoice_id)
        if invoice.status != "draft":
            return _error("يمكن إلغاء المسودات فقط. الفاتورة المرحلة لا تُلغى بالحذف؛ يلزم مستند عكسي معتمد.", 409)
        invoice.status = "cancelled"
        invoice.save(update_fields=["status"])
        AuditLog.objects.create(
            entity_type=f"{invoice_type}_invoice",
            entity_id=invoice.pk,
            action="draft_cancelled",
            details={"invoice_no": invoice.invoice_no},
        )
        return Response({"id": invoice.pk, "invoice_no": invoice.invoice_no, "status": invoice.status})


class InvoicePostingAPIView(APIView):
    permission_classes = [RMSRolePermission]

    def post(self, request, invoice_type, invoice_id):
        try:
            invoice = post_invoice(
                invoice_type=invoice_type,
                invoice_id=invoice_id,
                idempotency_key=str(request.data.get("idempotency_key", "")),
            )
            return Response({
                "id": invoice.pk,
                "invoice_no": invoice.invoice_no,
                "status": invoice.status,
                "posted_at": invoice.posted_at.isoformat() if invoice.posted_at else None,
            })
        except (KeyError, TypeError, ValueError, ValidationError, IntegrityError) as exc:
            return _error(getattr(exc, "message", str(exc)))


class InvoiceExchangeAPIView(APIView):
    permission_classes = [RMSRolePermission]

    def get(self, request):
        try:
            rows = list_invoice_exchanges(
                invoice_type=request.query_params.get("invoice_type", ""),
                invoice_id=request.query_params.get("invoice_id"),
            )
            return Response(rows)
        except (TypeError, ValueError, ValidationError) as exc:
            return _error(getattr(exc, "message", str(exc)))

    def post(self, request, exchange_id=None):
        try:
            if exchange_id is not None:
                return Response(reverse_invoice_exchange(exchange_id=exchange_id))
            data = request.data
            result = create_invoice_exchange(
                invoice_type=data.get("invoice_type"),
                invoice_id=data.get("invoice_id"),
                cash_amount=data.get("cash_amount", "0"),
                financial_account_id=data.get("financial_account_id"),
                goods_lines=data.get("goods_lines", []),
                idempotency_key=data.get("idempotency_key", ""),
                payment_method=data.get("payment_method", "cash"),
                settlement_date=data.get("settlement_date"),
                reference_no=data.get("reference_no", ""),
                notes=data.get("notes", ""),
            )
            return Response(result, status=201)
        except (KeyError, TypeError, ValueError, ValidationError, IntegrityError) as exc:
            return _error(getattr(exc, "message", str(exc)))


class InvoiceLookupAPIView(APIView):
    permission_classes = [RMSRolePermission]

    def get(self, request):
        kind = request.query_params.get("type", "sales")
        number = request.query_params.get("number", "").strip()
        if kind == "sales":
            invoices = SalesInvoice.objects.filter(status="posted")
            if number:
                invoices = invoices.filter(invoice_no__icontains=number)
            return Response([{
                "id": inv.id, "invoice_no": inv.invoice_no, "invoice_date": inv.invoice_date.isoformat(),
                "branch_id": inv.branch_id, "customer_id": inv.customer_id,
                "party_name": inv.customer.name,
                "lines": [{
                    "source_line_id": line.id, "item_id": line.item_id,
                    "item_code": line.item.code, "item_name": line.item.name, "item_model": line.item.model,
                    "quantity": str(line.quantity), "unit_price": str(line.unit_price),
                    "original_unit_cost": str(line.original_unit_cost) if line.original_unit_cost is not None else None,
                    "available_quantity": str(_available_source_quantity(line.id, "sales")),
                } for line in inv.lines.select_related("item").all()],
            } for inv in invoices.select_related("customer").order_by("-invoice_date")[:200]])
        if kind == "purchase":
            invoices = PurchaseInvoice.objects.filter(status="posted")
            if number:
                invoices = invoices.filter(invoice_no__icontains=number)
            return Response([{
                "id": inv.id, "invoice_no": inv.invoice_no, "invoice_date": inv.invoice_date.isoformat(),
                "branch_id": inv.branch_id, "supplier_id": inv.supplier_id,
                "party_name": inv.supplier.name, "party_id": inv.supplier_id,
                "lines": [{
                    "source_line_id": line.id, "item_id": line.item_id,
                    "item_code": line.item.code, "item_name": line.item.name, "item_model": line.item.model,
                    "quantity": str(line.quantity), "unit_price": str(line.unit_cost),
                    "available_quantity": str(_available_source_quantity(line.id, "purchase")),
                } for line in inv.lines.select_related("item").all()],
            } for inv in invoices.select_related("supplier").order_by("-invoice_date")[:50]])
        return _error("نوع الفاتورة يجب أن يكون sales أو purchase.")


def _available_source_quantity(source_line_id, return_type):
    base = ReturnLine.objects.filter(
        original_invoice_line_id=source_line_id,
        return_header__return_type=return_type,
    )
    pending = base.filter(
        return_header__status__in=["received", "inspecting", "calculated", "approved"],
    ).aggregate(total=Sum("requested_quantity"))["total"] or Decimal("0")
    posted_accepted = base.filter(
        return_header__status="posted",
    ).aggregate(total=Sum("accepted_quantity"))["total"] or Decimal("0")
    model = SalesInvoiceLine if return_type == "sales" else PurchaseInvoiceLine
    quantity = model.objects.values_list("quantity", flat=True).get(pk=source_line_id)
    return quantity - pending - posted_accepted


class ConsumptionPolicyAPIView(APIView):
    permission_classes = [RMSRolePermission]

    def get(self, request):
        logs = AuditLog.objects.filter(entity_type="consumption_policy").order_by("-created_at")
        history = {}
        for log in logs:
            history.setdefault(log.entity_id, []).append({"at": log.created_at.isoformat(), "user": log.details.get("actor"), "before": log.details.get("before"), "after": {"effective_from": log.details.get("effective_from"), "effective_to": log.details.get("effective_to"), "tiers": log.details.get("tiers")}})
        rows = ItemConsumptionRule.objects.select_related("item").prefetch_related("tiers").order_by(
            "item__name", "-effective_from"
        )
        return Response([{
            "id": rule.pk, "item_id": rule.item_id, "item_code": rule.item.code,
            "item_name": rule.item.name, "item_model": rule.item.model, "effective_from": rule.effective_from.isoformat(),
            "effective_to": rule.effective_to.isoformat() if rule.effective_to else None,
            "is_active": rule.is_active, "history": history.get(rule.pk, []),
            "tiers": [{
                "month_number": tier.month_number, "value_type": tier.value_type,
                "value": str(tier.value),
            } for tier in sorted(rule.tiers.all(), key=lambda x: x.month_number)],
        } for rule in rows])

    @transaction.atomic
    def delete(self, request, policy_id=None):
        if not policy_id:
            return _error("حدد السياسة المطلوب حذفها.", 400)
        rule = ItemConsumptionRule.objects.select_for_update().filter(pk=policy_id).first()
        if not rule:
            return _error("السياسة غير موجودة.", 404)
        if rule.is_active:
            return _error("لا يمكن حذف سياسة الاستهلاك الحالية. يمكن حذف السياسات التاريخية غير النشطة فقط.", 409)
        # Keep policies that may be needed to explain already-calculated return consumption.
        if ReturnPieceDetail.objects.filter(return_line__item_id=rule.item_id, consumption_amount__isnull=False).exists():
            return _error("لا يمكن حذف هذه السياسة لأنها مرتبطة بقطع مرتجعات لها حساب استهلاك محفوظ. احتفظ بها كسجل تاريخي.", 409)
        AuditLog.objects.filter(entity_type="consumption_policy", entity_id=rule.pk).delete()
        rule.tiers.all().delete()
        rule.delete()
        return Response({"deleted": True, "id": policy_id})

    @transaction.atomic
    def post(self, request):
        try:
            item = get_object_or_404(Item, pk=request.data.get("item_id"), is_active=True)
            effective_from = date.fromisoformat(str(request.data.get("effective_from", "")))
            raw_tiers = request.data.get("tiers") or []
            expected_months = min(item.warranty_months or 12, 12)
            if len(raw_tiers) != expected_months:
                return _error(f"يجب إدخال {expected_months} شريحة استهلاك بالضبط حسب مدة الضمان.")
            normalized = {}
            for raw in raw_tiers:
                month = int(raw.get("month_number"))
                value_type = str(raw.get("value_type", ""))
                value = _decimal(raw.get("value"), "قيمة شريحة الاستهلاك")
                if month < 1 or month > expected_months or month in normalized:
                    return _error("أرقام الشرائح يجب أن تكون فريدة وضمن مدة الضمان.")
                if value_type not in ("percent", "fixed") or value < 0:
                    return _error("نوع أو قيمة شريحة الاستهلاك غير صحيحة.")
                if value_type == "percent" and value > 100:
                    return _error("نسبة الاستهلاك لا يمكن أن تتجاوز 100%.")
                normalized[month] = (value_type, value)
            if set(normalized) != set(range(1, expected_months + 1)):
                return _error("يجب إدخال جميع الشهور المطلوبة دون نقص.")

            raw_to = request.data.get("effective_to")
            effective_to = date.fromisoformat(str(raw_to)) if raw_to else None
            if effective_to and effective_to < effective_from:
                return _error("تاريخ النهاية لا يمكن أن يسبق تاريخ البداية.")
            Item.objects.select_for_update().get(pk=item.pk)
            rules = list(ItemConsumptionRule.objects.select_for_update().filter(item=item).order_by("effective_from", "pk"))
            policy_id = request.data.get("policy_id")
            rule = next((r for r in rules if str(r.pk) == str(policy_id)), None) if policy_id else None
            if policy_id and not rule:
                return _error("السياسة غير موجودة لهذا الصنف.", 404)
            if not policy_id:
                rule = next((r for r in rules if r.effective_from == effective_from), None)
            for other in rules:
                if other.pk == (rule.pk if rule else None):
                    continue
                if (other.effective_to is None or other.effective_to >= effective_from) and (effective_to is None or other.effective_from <= effective_to):
                    return _error("فترة السياسة تتداخل مع سياسة أخرى لنفس الصنف.")
            before = None
            if rule:
                before = {"effective_from": rule.effective_from.isoformat(), "effective_to": rule.effective_to.isoformat() if rule.effective_to else None, "tiers": [{"month_number": t.month_number, "value_type": t.value_type, "value": str(t.value)} for t in rule.tiers.all()]}
                rule.effective_from = effective_from
                rule.effective_to = effective_to
                rule.after_month_12_mode = "manual"
                rule.is_active = False
                rule.save(update_fields=["effective_from", "effective_to", "after_month_12_mode", "is_active"])
                rule.tiers.all().delete()
            else:
                rule = ItemConsumptionRule.objects.create(item=item, effective_from=effective_from, effective_to=effective_to, after_month_12_mode="manual", is_active=False)
            ItemConsumptionRule.objects.filter(item=item, is_active=True).update(is_active=False)
            latest = ItemConsumptionRule.objects.filter(item=item).order_by("-effective_from", "-pk").first()
            latest.is_active = True
            latest.save(update_fields=["is_active"])
            rule.refresh_from_db()
            ItemConsumptionTier.objects.bulk_create([
                ItemConsumptionTier(
                    rule=rule, month_number=month, value_type=value_type, value=value
                )
                for month, (value_type, value) in sorted(normalized.items())
            ])
            AuditLog.objects.create(
                entity_type="consumption_policy",
                entity_id=rule.pk,
                action="policy_saved",
                details={
                    "item_id": item.pk,
                    "effective_from": effective_from.isoformat(),
                    "effective_to": effective_to.isoformat() if effective_to else None,
                    "before": before,
                    "actor": request.user.get_username() if request.user.is_authenticated else None,
                    "tiers": [{
                        "month_number": month,
                        "value_type": value_type,
                        "value": str(value),
                    } for month, (value_type, value) in sorted(normalized.items())],
                },
            )
            return Response({
                "id": rule.pk, "item_id": item.pk, "item_name": item.name, "item_model": item.model,
                "effective_from": rule.effective_from.isoformat(),
                "effective_to": rule.effective_to.isoformat() if rule.effective_to else None,
                "is_active": rule.is_active,
                "tiers_count": expected_months,
            }, status=201)
        except (TypeError, ValueError, ValidationError) as exc:
            return _error(getattr(exc, "message", str(exc)))


def _prepare_return_pieces(raw, item_id, quantity, request_date, source=None, return_supplier_id=None):
    pieces = raw.get("pieces")
    item = Item.objects.get(pk=item_id)
    if pieces is None:
        raise ValueError(f"تسجيل سجل مستقل لكل قطعة مطلوب للصنف {item.name}.")
    if not isinstance(pieces, list) or quantity != quantity.to_integral_value() or len(pieces) != int(quantity):
        raise ValueError("يجب إدخال سجل مستقل لكل قطعة، بعدد يساوي الكمية الصحيحة.")
    allowed_suppliers = set(item.supplier_links.filter(is_active=True).values_list("supplier_id", flat=True))
    result, codes, source_ids = [], set(), set()
    available_ids = set(available_supplier_source_pieces(source, return_supplier_id).values_list("pk", flat=True)) if source else set()
    import re
    for piece in pieces:
        if not isinstance(piece, dict): raise ValueError("بيانات القطعة غير صحيحة.")
        code = str(piece.get("piece_code") or "").strip()
        if code and (not re.fullmatch(r"\d{2}-\d{2}-\d{6}", code) or code[:5] != request_date.strftime("%y-%m")):
            raise ValueError("كود القطعة يجب أن يكون بصيغة YY-MM-NNNNNN لنفس شهر الطلب.")
        if code and code in codes: raise ValueError("كود القطعة مكرر.")
        codes.add(code)
        raw_date = piece.get("production_date")
        production_date = date.fromisoformat(str(raw_date)) if raw_date else None
        if production_date and production_date > request_date: raise ValueError("تاريخ الإنتاج لا يمكن أن يكون بعد تاريخ الطلب.")
        source_piece_id = None
        if source:
            try:
                source_piece_id = int(piece.get("source_customer_piece_id") or 0)
            except (TypeError, ValueError):
                raise ValueError("اختر قطعة مرتجع العميل الأصلية.")
            if source_piece_id not in available_ids or source_piece_id in source_ids:
                raise ValueError("القطعة الأصلية غير متاحة أو مكررة.")
            source_ids.add(source_piece_id)
        supplier_id = piece.get("supplier_id") or None
        if source:
            supplier_id = return_supplier_id
        elif supplier_id:
            supplier_id = int(supplier_id)
            if supplier_id not in allowed_suppliers: raise ValueError("المورد غير مرتبط بالصنف.")
        elif len(allowed_suppliers) == 1: supplier_id = next(iter(allowed_suppliers))
        elif allowed_suppliers: raise ValueError("اختر الشركة المرتبطة لكل قطعة.")
        result.append({"piece_code": code, "production_date": production_date, "supplier_id": supplier_id, "source_customer_piece_id": source_piece_id})
    if codes - {""} and ReturnPieceDetail.objects.filter(piece_code__in=codes - {""}).exists():
        raise ValueError("أحد أكواد القطع مستخدم بالفعل.")
    return result


def _next_piece_code(request_date):
    period = request_date.strftime("%y-%m")
    with connection.cursor() as cursor:
        while True:
            cursor.execute("""INSERT INTO return_piece_code_sequences(period,last_number) VALUES (%s,1)
                ON CONFLICT(period) DO UPDATE SET last_number=return_piece_code_sequences.last_number+1
                WHERE return_piece_code_sequences.last_number < 999999 RETURNING last_number""", [period])
            row = cursor.fetchone()
            if not row: raise ValueError("تم استنفاد أكواد القطع لهذا الشهر.")
            code = f"{period}-{row[0]:06d}"
            if not ReturnPieceDetail.objects.filter(piece_code=code).exists(): return code


class ReturnListCreateAPIView(APIView):
    permission_classes = [RMSRolePermission]

    def get(self, request):
        rows = ReturnHeader.objects.all().order_by("-request_date", "-id")
        kind, status = request.query_params.get("type"), request.query_params.get("status")
        if kind:
            rows = rows.filter(return_type=kind)
        if status:
            rows = rows.filter(status=status)
        return Response([{
            "id": x.id, "return_no": x.return_no, "return_type": x.return_type,
            "status": x.status, "request_date": x.request_date.isoformat(),
            "customer": x.customer.name if x.customer_id else None,
            "supplier": x.supplier.name if x.supplier_id else None,
            "branch": x.branch.name,
            "source_type": "invoice" if (x.original_sales_invoice_id or x.original_purchase_invoice_id)
                else "external" if x.no_invoice_reason == "فاتورة خارجية غير مسجلة داخل النظام"
                else "manual",
        } for x in rows.select_related("customer", "supplier", "branch")[:200]])

    @transaction.atomic
    def post(self, request):
        data = request.data
        kind = data.get("return_type")
        if kind not in ("sales", "purchase"):
            return _error("نوع المرتجع غير صحيح.")
        invoice_id = data.get("invoice_id")
        invoice = None
        try:
            raw_invoice_ids = data.get("invoice_ids") or ([invoice_id] if invoice_id else [])
            if not isinstance(raw_invoice_ids, (list, tuple)):
                raise ValueError("اختر الفواتير بصورة صحيحة.")
            invoice_ids = [int(value) for value in raw_invoice_ids]
            if any(value <= 0 for value in invoice_ids) or len(set(invoice_ids)) != len(invoice_ids):
                raise ValueError("لا يمكن تكرار الفاتورة أو اختيار رقم غير صحيح.")
            if invoice_id and int(invoice_id) not in invoice_ids:
                raise ValueError("الفاتورة الرئيسية يجب أن تكون ضمن الفواتير المختارة.")
        except (TypeError, ValueError) as exc:
            return _error(str(exc))
        if kind == "purchase" and len(invoice_ids) > 1:
            return _error("مرتجع المشتريات يقبل فاتورة واحدة فقط.")
        if invoice_ids:
            invoice_model = SalesInvoice if kind == "sales" else PurchaseInvoice
            invoices = {x.pk: x for x in invoice_model.objects.filter(pk__in=invoice_ids, status="posted")}
            if len(invoices) != len(invoice_ids):
                return _error("إحدى الفواتير غير موجودة أو غير معتمدة.")
            invoice = invoices[invoice_ids[0]]
            if kind == "sales" and any(x.customer_id != invoice.customer_id or x.branch_id != invoice.branch_id for x in invoices.values()):
                return _error("يجب أن تكون جميع الفواتير لنفس العميل والفرع.")
        return_no = str(data.get("return_no", "")).strip()
        if not return_no:
            return_no = _next_document_number("sales_return" if kind == "sales" else "purchase_return")
        try:
            request_date = date.fromisoformat(str(data.get("request_date", date.today().isoformat())))
            if request_date > timezone.localdate():
                raise ValueError("تاريخ طلب المرتجع لا يمكن أن يكون في المستقبل.")
            if invoice and any(selected.invoice_date > request_date for selected in invoices.values()):
                raise ValueError("تاريخ الفاتورة لا يمكن أن يكون بعد تاريخ طلب المرتجع.")
            branch_id = int(data.get("branch_id") or (invoice.branch_id if invoice else 0))
            if not branch_id:
                return _error("اختر الفرع.")
            get_object_or_404(Branch, pk=branch_id, is_active=True)
            warehouse_id = data.get("warehouse_id") or None
            if not warehouse_id:
                return _error("اختر المخزن.")
            warehouse = get_object_or_404(Warehouse, pk=warehouse_id, branch_id=branch_id, is_active=True)
            header_values = {
                "return_no": return_no, "return_type": kind, "branch_id": branch_id,
                "warehouse_id": warehouse.pk, "request_date": request_date,
                "notes": str(data.get("notes", "")).strip() or None,
            }
            if invoice:
                if branch_id != invoice.branch_id:
                    return _error("فرع المرتجع يجب أن يطابق فرع الفاتورة الأصلية.")
                header_values["original_invoice_date"] = invoice.invoice_date
                header_values["external_invoice_no"] = invoice.invoice_no
                if kind == "sales":
                    header_values.update(customer_id=invoice.customer_id, original_sales_invoice=invoice)
                else:
                    header_values.update(supplier_id=invoice.supplier_id, original_purchase_invoice=invoice)
            else:
                no_invoice_reason = str(data.get("no_invoice_reason", "")).strip()
                original_date = date.fromisoformat(str(data.get("original_invoice_date") or (data.get("lines") or [{}])[0].get("original_invoice_date") or ""))
                if not no_invoice_reason:
                    return _error("اكتب سبب عدم وجود الفاتورة.")
                header_values.update({
                    "original_invoice_date": original_date,
                    "external_invoice_no": str(data.get("external_invoice_no") or (data.get("lines") or [{}])[0].get("external_invoice_no") or "").strip() or None,
                    "no_invoice_reason": no_invoice_reason,
                })
                party_id = data.get("customer_id") if kind == "sales" else data.get("supplier_id")
                if not party_id:
                    return _error("اختر العميل." if kind == "sales" else "اختر المورد.")
                party_model = Customer if kind == "sales" else Supplier
                party = get_object_or_404(party_model, pk=party_id, is_active=True)
                header_values["customer_id" if kind == "sales" else "supplier_id"] = party.pk

            raw_lines = data.get("lines") or []
            if not raw_lines:
                return _error("يجب إضافة صنف واحد على الأقل.")
            prepared = []
            customer_source = None
            seen = set()
            source_model = SalesInvoiceLine if kind == "sales" else PurchaseInvoiceLine
            for raw in raw_lines:
                customer_source_id = int(raw.get("source_customer_return_line_id") or 0)
                if customer_source_id:
                    if kind != "purchase":
                        return _error("ربط مرتجع العميل متاح لمرتجع المشتريات فقط.")
                    customer_source = get_object_or_404(ReturnLine.objects.select_for_update(), pk=customer_source_id, return_header__return_type="sales", return_header__status="posted")
                qty = _decimal(raw.get("requested_quantity"), "الكمية")
                if qty <= 0:
                    return _error("الكمية يجب أن تكون أكبر من صفر.")
                if invoice and raw.get("source_line_id"):
                    source_id = int(raw.get("source_line_id") or 0)
                    if not source_id or source_id in seen:
                        return _error("سطر الفاتورة غير صحيح أو مكرر.")
                    seen.add(source_id)
                    source = get_object_or_404(source_model, pk=source_id, invoice_id__in=invoice_ids if kind == "sales" else [invoice.pk])
                    available = _available_source_quantity(source.pk, kind)
                    if qty > available:
                        return _error(f"الكمية المطلوبة للصنف {source.item.name} أكبر من الكمية القابلة للارتجاع ({available}).")
                    price = source.unit_price if kind == "sales" else source.unit_cost
                    cost = source.original_unit_cost if kind == "sales" else None
                    if kind == "sales" and cost is None:
                        return _error(f"تكلفة المخزون التاريخية للصنف {source.item.name} غير مسجلة.")
                    prepared.append({
                        "item_id": source.item_id, "source_line_id": source.pk,
                        "external_invoice_no": source.invoice.invoice_no, "original_invoice_date": source.invoice.invoice_date,
                        "quantity": qty, "price": price, "cost": cost,
                    })
                else:
                    item_id = int(raw.get("item_id") or 0)
                    if item_id <= 0:
                        return _error("الصنف غير صحيح.")
                    line_date = date.fromisoformat(str(raw.get("original_invoice_date") or (invoice.invoice_date if invoice else original_date)))
                    if line_date > request_date:
                        raise ValueError("تاريخ الفاتورة لا يمكن أن يكون بعد تاريخ طلب المرتجع.")
                    line_invoice_no = str(raw.get("external_invoice_no") or data.get("external_invoice_no") or "").strip()
                    if invoice and not line_invoice_no:
                        return _error("أدخل رقم الفاتورة الخارجية للصنف.")
                    if len(line_invoice_no) > 60:
                        return _error("رقم الفاتورة لا يتجاوز 60 حرفًا.")
                    line_key = (line_invoice_no, line_date, item_id)
                    if line_key in seen:
                        return _error("الصنف مكرر داخل نفس الفاتورة.")
                    seen.add(line_key)
                    item = get_object_or_404(Item, pk=item_id, is_active=True)
                    price = _decimal(raw.get("unit_price"), "سعر الوحدة")
                    cost_raw = raw.get("unit_cost")
                    cost = _decimal(cost_raw, "تكلفة الوحدة") if cost_raw not in (None, "") else None
                    if price < 0 or (cost is not None and cost < 0):
                        return _error("السعر والتكلفة لا يمكن أن يكونا سالبين.")
                    if kind == "sales" and cost is None:
                        return _error(f"أدخل تكلفة المخزون للصنف {item.name} قبل استلام مرتجع المبيعات.")
                    prepared.append({
                        "item_id": item.pk, "source_line_id": None,
                        "external_invoice_no": line_invoice_no or None, "original_invoice_date": line_date,
                        "quantity": qty, "price": price, "cost": cost,
                    })

            requested_by_source = {}
            for prepared_line, raw_line in zip(prepared, raw_lines):
                source_id = int(raw_line.get("source_customer_return_line_id") or 0)
                if kind == "purchase" and not source_id:
                    return _error("اختر البضاعة القادمة من مرتجع العميل لكل صنف.")
                if source_id and customer_source is None:
                    return _error("مصدر مرتجع العميل غير صحيح.")
                if source_id and not ReturnLine.objects.filter(pk=source_id, item_id=prepared_line["item_id"], return_header__warehouse_id=header_values["warehouse_id"]).exists():
                    return _error("صنف ومخزن مرتجع العميل يجب أن يطابقا مرتجع المورد.")
                if source_id:
                    source = ReturnLine.objects.get(pk=source_id)
                    if source.item.supplier_links.filter(is_active=True).exists() and not source.item.supplier_links.filter(is_active=True, supplier_id=header_values["supplier_id"]).exists():
                        return _error("المورد غير مرتبط بالصنف القادم من العميل.")
                    reserved = ReturnLine.objects.filter(source_customer_return_line_id=source_id, return_header__return_type="purchase", return_header__supplier_id=header_values["supplier_id"], return_header__status__in=["received","inspecting","calculated","approved","posted"]).aggregate(total=Sum(models.F("requested_quantity") - models.F("rejected_quantity"), output_field=models.DecimalField()))["total"] or Decimal("0")
                    eligible = supplier_source_quantity(source, header_values["supplier_id"])
                    requested_by_source[source_id] = requested_by_source.get(source_id, Decimal("0")) + prepared_line["quantity"]
                    if requested_by_source[source_id] > eligible - reserved:
                        return _error("الكمية تتجاوز المتاح من مرتجع العميل أو القطع غير مخصصة للمورد.")
                prepared_line["customer_source_id"] = source_id or None
            all_codes, all_source_pieces = set(), set()
            for line, raw in zip(prepared, raw_lines):
                source = ReturnLine.objects.select_for_update().get(pk=line["customer_source_id"]) if line["customer_source_id"] else None
                line["pieces"] = _prepare_return_pieces(raw, line["item_id"], line["quantity"], request_date, source, header_values.get("supplier_id"))
                codes = {p["piece_code"] for p in line["pieces"] if p["piece_code"]}
                if all_codes.intersection(codes): return _error("كود القطعة مكرر داخل أمر المرتجع.")
                all_codes.update(codes)
                source_piece_ids = {p["source_customer_piece_id"] for p in line["pieces"] if p["source_customer_piece_id"]}
                if all_source_pieces.intersection(source_piece_ids): return _error("قطعة مرتجع العميل مكررة داخل الطلب.")
                all_source_pieces.update(source_piece_ids)
            header = ReturnHeader.objects.create(**header_values)
            for line in prepared:
                created_line = ReturnLine.objects.create(
                    return_header=header, item_id=line["item_id"],
                    original_invoice_line_id=line["source_line_id"],
                    external_invoice_no=line.get("external_invoice_no"), original_invoice_date=line.get("original_invoice_date"),
                    source_customer_return_line_id=line["customer_source_id"],
                    requested_quantity=line["quantity"],
                    original_unit_price=line["price"],
                    original_unit_cost=line["cost"],
                )
                for piece in line["pieces"]:
                    ReturnPieceDetail.objects.create(return_line=created_line, original_invoice_line_id=line["source_line_id"], piece_code=piece["piece_code"] or _next_piece_code(request_date), production_date=piece["production_date"], supplier_id=piece["supplier_id"], source_customer_piece_id=piece["source_customer_piece_id"])
            AuditLog.objects.create(
                entity_type="return", entity_id=header.pk, action="received",
                details={
                    "return_no": return_no, "return_type": kind,
                    "invoice_id": invoice.pk if invoice else None,
                    "source_type": "invoice" if invoice else "manual",
                    "external_invoice_no": header.external_invoice_no,
                    "no_invoice_reason": header.no_invoice_reason,
                    "line_count": len(prepared),
                },
            )
            return Response(_return_data(header), status=201)
        except (KeyError, TypeError, ValueError, ValidationError, IntegrityError) as exc:
            # The exception is converted to an API response inside atomic(); explicitly
            # roll back header, lines, pieces, sequences and audit writes as one unit.
            transaction.set_rollback(True)
            return _error(getattr(exc, "message", str(exc)))


class ReturnDetailAPIView(APIView):
    permission_classes = [RMSRolePermission]

    def get(self, request, return_id):
        header = get_object_or_404(ReturnHeader, pk=return_id)
        return Response(_return_data(header))

    def post(self, request, return_id):
        header = get_object_or_404(ReturnHeader, pk=return_id)
        if header.status != "inspecting" or header.return_type != "sales":
            return _error("المعاينة متاحة أثناء فحص مرتجع المبيعات فقط.")
        try:
            piece = get_object_or_404(ReturnPieceDetail.objects.select_related("return_line__item"), pk=int(request.data["piece_id"]), return_line__return_header=header)
            line = piece.return_line
            basis = request.data.get("date_basis")
            if basis not in ("invoice", "production"):
                raise ValueError("نوع تاريخ الاستهلاك غير صحيح.")
            calc_date = date.fromisoformat(str(request.data["calculation_date"]))
            invoice_date = line.original_invoice_date or header.original_invoice_date or header.request_date
            if line.original_invoice_line_id:
                invoice_date = SalesInvoiceLine.objects.get(pk=line.original_invoice_line_id).invoice.invoice_date
            start = piece.production_date if basis == "production" else invoice_date
            if not start:
                raise ValueError("تاريخ الإنتاج غير مسجل للقطعة.")
            if start > calc_date:
                raise ValueError("تاريخ البداية بعد تاريخ الحساب.")
            rule = ItemConsumptionRule.objects.filter(item=line.item, effective_from__lte=invoice_date).filter(Q(effective_to__isnull=True) | Q(effective_to__gte=invoice_date)).order_by("-effective_from").first()
            if not rule:
                raise ValueError("لا توجد سياسة استهلاك سارية.")
            months = _months_elapsed(start, calc_date)
            if months > 12:
                return Response({"manual": True, "amount": None, "months": months})
            tier = ItemConsumptionTier.objects.get(rule=rule, month_number=min(12, max(1, months)))
            amount = money(line.original_unit_price * tier.value / Decimal("100")) if tier.value_type == "percent" else min(money(tier.value), money(line.original_unit_price))
            return Response({"manual": False, "amount": str(amount), "months": months})
        except (ValueError, KeyError, ItemConsumptionTier.DoesNotExist) as exc:
            return _error(str(exc) or "لا توجد شريحة استهلاك لهذا الشهر.")

    @transaction.atomic
    def patch(self, request, return_id):
        header = get_object_or_404(ReturnHeader.objects.select_for_update(), pk=return_id)
        if request.data.get("action") == "admin_correct_notes":
            if not request.user.is_superuser:
                return _error("تصحيح ملاحظات المرتجع متاح لمدير النظام فقط.", 403)
            reason, notes = request.data.get("reason"), request.data.get("notes")
            if not isinstance(reason, str) or not reason.strip() or len(reason.strip()) > 500:
                return _error("سبب التصحيح مطلوب وبحد أقصى 500 حرف.")
            if not isinstance(notes, str) or len(notes) > 5000:
                return _error("الملاحظات يجب أن تكون نصًا لا يتجاوز 5000 حرف.")
            old_notes = header.notes or ""
            if notes == old_notes:
                return _error("لم تتغير الملاحظات.")
            header.notes = notes
            header.save(update_fields=["notes"])
            AuditLog.objects.create(entity_type="return", entity_id=header.pk, action="admin_notes_corrected",
                details={"actor_id": request.user.pk, "reason": reason.strip(), "old_value": old_notes, "new_value": notes})
            return Response(_return_data(header))
        if request.data.get("action") == "admin_correct_external_reference":
            if not request.user.is_superuser:
                return _error("تصحيح رقم الفاتورة متاح لمدير النظام فقط.", 403)
            reason = request.data.get("reason")
            old_no = request.data.get("old_external_invoice_no")
            new_no = request.data.get("external_invoice_no")
            if not isinstance(reason, str) or not reason.strip() or len(reason.strip()) > 500:
                return _error("سبب التصحيح مطلوب وبحد أقصى 500 حرف.")
            if not isinstance(old_no, str) or not isinstance(new_no, str) or not new_no.strip() or len(new_no.strip()) > 60:
                return _error("رقم الفاتورة الجديد مطلوب ولا يتجاوز 60 حرفًا.")
            old_no, new_no = old_no.strip(), new_no.strip()
            if old_no == new_no:
                return _error("لم يتغير رقم الفاتورة.")
            try:
                reference_date = date.fromisoformat(str(request.data.get("original_invoice_date") or ""))
            except ValueError:
                return _error("تاريخ الفاتورة الأصلية مطلوب.")
            rows = ReturnLine.objects.select_for_update().filter(
                return_header=header, original_invoice_line_id__isnull=True, external_invoice_no=old_no,
                original_invoice_date=reference_date)
            if not rows.exists():
                return _error("لم يتم العثور على الفاتورة الخارجية.")
            if ReturnLine.objects.filter(return_header=header, original_invoice_line_id__isnull=True,
                                         external_invoice_no=new_no, original_invoice_date=reference_date).exists():
                return _error("رقم الفاتورة الجديد مستخدم لنفس التاريخ.")
            line_ids = list(rows.values_list("pk", flat=True))
            rows.update(external_invoice_no=new_no)
            if header.external_invoice_no == old_no and header.original_invoice_date == reference_date:
                header.external_invoice_no = new_no
                header.save(update_fields=["external_invoice_no"])
            AuditLog.objects.create(entity_type="return", entity_id=header.pk, action="admin_external_reference_corrected",
                details={"actor_id": request.user.pk, "reason": reason.strip(), "old_value": old_no,
                         "new_value": new_no, "original_invoice_date": str(reference_date), "line_ids": line_ids})
            return Response(_return_data(header))
        if header.status not in ("received", "inspecting"):
            return _error("لا يمكن تعديل بيانات أمر المرتجع بعد حسابه أو اعتماده.")
        edit_action = request.data.get("action")
        if edit_action == "update_external_invoice":
            try:
                old_no = str(request.data.get("old_external_invoice_no") or "").strip()
                old_date = date.fromisoformat(str(request.data.get("old_original_invoice_date") or ""))
                new_no = str(request.data.get("external_invoice_no") or "").strip()
                new_date = date.fromisoformat(str(request.data.get("original_invoice_date") or ""))
                if not old_no or not new_no or len(new_no) > 60:
                    raise ValueError("رقم الفاتورة الخارجية مطلوب ولا يتجاوز 60 حرفًا.")
                if new_date > header.request_date:
                    raise ValueError("تاريخ الفاتورة لا يمكن أن يكون بعد تاريخ المرتجع.")
                if ReturnLine.objects.filter(
                    return_header=header, original_invoice_line_id__isnull=True,
                    external_invoice_no=new_no, original_invoice_date=new_date,
                ).exclude(external_invoice_no=old_no, original_invoice_date=old_date).exists():
                    raise ValueError("توجد بالفعل مجموعة فاتورة بهذا الرقم والتاريخ داخل أمر المرتجع.")
                group = ReturnLine.objects.select_for_update().filter(
                    return_header=header, original_invoice_line_id__isnull=True,
                    external_invoice_no=old_no, original_invoice_date=old_date,
                )
                rows = list(group)
                if not rows:
                    raise ValueError("الفاتورة الخارجية المحددة غير موجودة داخل الأمر.")
                if any(row.accepted_quantity or row.rejected_quantity or row.pieces.exclude(inspection_status="pending").exists()
                       or ReturnCalculation.objects.filter(return_line=row).exists() for row in rows):
                    raise ValueError("لا يمكن تعديل بيانات فاتورة بدأ فحص أصنافها.")
                group.update(external_invoice_no=new_no, original_invoice_date=new_date)
                if not header.original_sales_invoice_id and not header.original_purchase_invoice_id and header.external_invoice_no == old_no and header.original_invoice_date == old_date:
                    header.external_invoice_no = new_no
                    header.original_invoice_date = new_date
                    header.save(update_fields=["external_invoice_no", "original_invoice_date"])
                AuditLog.objects.create(entity_type="return", entity_id=header.pk, action="external_invoice_updated",
                                        details={"previous_invoice_no": old_no, "previous_invoice_date": str(old_date),
                                                 "invoice_no": new_no, "invoice_date": str(new_date),
                                                 "line_ids": [row.pk for row in rows]})
                return Response(_return_data(header))
            except (TypeError, ValueError, ValidationError) as exc:
                return _error(getattr(exc, "message", str(exc)))
        if edit_action in ("remove_line", "remove_invoice", "update_quantity", "update_piece", "update_external_line"):
            if header.status not in ("received", "inspecting"):
                return _error("لا يمكن تعديل أمر المرتجع بعد احتسابه أو اعتماده أو ترحيله.")
            try:
                def ensure_removable(line):
                    if line.accepted_quantity or line.rejected_quantity:
                        raise ValueError("لا يمكن حذف أو تعديل صنف بدأ فحصه.")
                    if line.pieces.exclude(inspection_status="pending").exists():
                        raise ValueError("لا يمكن حذف أو تعديل صنف تم فحص إحدى قطعه.")
                    if ReturnCalculation.objects.filter(return_line=line).exists():
                        raise ValueError("لا يمكن تعديل صنف له نتيجة احتساب محفوظة.")
                    if ReturnLine.objects.filter(source_customer_return_line=line).exists():
                        raise ValueError("لا يمكن حذف مرتجع عميل مرتبط بمرتجع مشتريات.")
                def remove_lines(lines):
                    rows = list(lines.select_for_update())
                    if not rows:
                        raise ValueError("لم يتم العثور على أصناف مرتبطة بالاختيار.")
                    if header.lines.count() - len(rows) < 1:
                        raise ValueError("لا يمكن حذف كل الأصناف؛ يجب أن يحتوي أمر المرتجع على صنف واحد على الأقل.")
                    for row in rows:
                        ensure_removable(row)
                    removed_ids = [row.pk for row in rows]
                    for row in rows:
                        row.pieces.all().delete()
                        row.delete()
                    return removed_ids

                if edit_action == "update_piece":
                    line = get_object_or_404(
                        ReturnLine.objects.select_for_update().select_related("item"),
                        pk=int(request.data.get("line_id") or 0), return_header=header,
                    )
                    ensure_removable(line)
                    piece = get_object_or_404(
                        ReturnPieceDetail.objects.select_for_update(), pk=int(request.data.get("piece_id") or 0),
                        return_line=line,
                    )
                    code = str(request.data.get("piece_code") or "").strip()
                    if not code:
                        code = _next_piece_code(header.request_date)
                    if not re.fullmatch(r"\d{2}-\d{2}-\d{6}", code) or code[:5] != header.request_date.strftime("%y-%m"):
                        raise ValueError("كود القطعة يجب أن يكون بصيغة YY-MM-NNNNNN لنفس شهر الطلب.")
                    if ReturnPieceDetail.objects.filter(piece_code=code).exclude(pk=piece.pk).exists():
                        raise ValueError("كود القطعة مستخدم بالفعل.")
                    raw_production_date = request.data.get("production_date") or None
                    production_date = date.fromisoformat(str(raw_production_date)) if raw_production_date else None
                    if production_date and production_date > header.request_date:
                        raise ValueError("تاريخ الإنتاج لا يمكن أن يكون بعد تاريخ الطلب.")
                    supplier_ids = set(line.item.supplier_links.filter(is_active=True).values_list("supplier_id", flat=True))
                    raw_supplier_id = request.data.get("supplier_id") or None
                    supplier_id = int(raw_supplier_id) if raw_supplier_id else None
                    if line.source_customer_return_line_id:
                        supplier_id = header.supplier_id
                    if supplier_id and supplier_id not in supplier_ids:
                        raise ValueError("الشركة غير مرتبطة بالصنف.")
                    if not supplier_id and len(supplier_ids) == 1:
                        supplier_id = next(iter(supplier_ids))
                    if supplier_ids and len(supplier_ids) > 1 and not supplier_id:
                        raise ValueError("اختر الشركة المسؤولة عن القطعة.")
                    piece.piece_code, piece.production_date, piece.supplier_id = code, production_date, supplier_id
                    piece.save(update_fields=["piece_code", "production_date", "supplier"])
                    AuditLog.objects.create(entity_type="return", entity_id=header.pk, action="piece_details_updated",
                                            details={"line_id": line.pk, "piece_id": piece.pk,
                                                     "piece_code": code, "production_date": str(production_date) if production_date else None,
                                                     "supplier_id": supplier_id})
                elif edit_action == "update_external_line":
                    line = get_object_or_404(
                        ReturnLine.objects.select_for_update().select_related("item"),
                        pk=int(request.data.get("line_id") or 0), return_header=header,
                    )
                    ensure_removable(line)
                    if line.original_invoice_line_id:
                        raise ValueError("أسعار وفواتير الأصناف المرتبطة بفاتورة داخلية لا تعدل من أمر المرتجع.")
                    item_id = int(request.data.get("item_id") or line.item_id)
                    item = get_object_or_404(Item, pk=item_id, is_active=True)
                    if line.source_customer_return_line_id and item.pk != line.item_id:
                        raise ValueError("لا يمكن تغيير صنف مرتبط بمرتجع عميل مصدر.")
                    if item.pk != line.item_id and ReturnLine.objects.filter(
                        return_header=header, original_invoice_line_id__isnull=True,
                        external_invoice_no=line.external_invoice_no,
                        original_invoice_date=line.original_invoice_date, item=item,
                    ).exclude(pk=line.pk).exists():
                        raise ValueError("الصنف موجود بالفعل داخل مجموعة الفاتورة نفسها.")
                    price = _decimal(request.data.get("original_unit_price"), "سعر الوحدة")
                    cost_raw = request.data.get("original_unit_cost")
                    cost = _decimal(cost_raw, "تكلفة الوحدة") if cost_raw not in (None, "") else None
                    if price < 0 or (cost is not None and cost < 0):
                        raise ValueError("السعر والتكلفة لا يمكن أن يكونا سالبين.")
                    if header.return_type == "sales" and cost is None:
                        raise ValueError("تكلفة الوحدة مطلوبة في مرتجع المبيعات.")
                    previous = {"item_id": line.item_id, "unit_price": str(line.original_unit_price),
                                "unit_cost": str(line.original_unit_cost) if line.original_unit_cost is not None else None}
                    line.item, line.original_unit_price, line.original_unit_cost = item, price, cost
                    line.save(update_fields=["item", "original_unit_price", "original_unit_cost"])
                    allowed = set(item.supplier_links.filter(is_active=True).values_list("supplier_id", flat=True))
                    sole_supplier = next(iter(allowed)) if len(allowed) == 1 else None
                    for piece in line.pieces.select_for_update().all():
                        if piece.supplier_id not in allowed:
                            piece.supplier_id = sole_supplier
                            piece.save(update_fields=["supplier"])
                    AuditLog.objects.create(entity_type="return", entity_id=header.pk, action="external_line_updated",
                                            details={"line_id": line.pk, "previous": previous,
                                                     "item_id": item.pk, "unit_price": str(price),
                                                     "unit_cost": str(cost) if cost is not None else None})
                elif edit_action == "remove_line":
                    line = get_object_or_404(ReturnLine.objects.select_for_update(), pk=int(request.data.get("line_id") or 0), return_header=header)
                    removed_ids = remove_lines(ReturnLine.objects.filter(pk=line.pk))
                    AuditLog.objects.create(entity_type="return", entity_id=header.pk, action="lines_removed",
                                            details={"line_ids": removed_ids, "reason": "manual_line_removal"})
                elif edit_action == "remove_invoice":
                    invoice_id = int(request.data.get("invoice_id") or 0)
                    invoice = None
                    if invoice_id:
                        if header.return_type == "sales":
                            invoice = get_object_or_404(SalesInvoice, pk=invoice_id, status="posted",
                                                        customer_id=header.customer_id, branch_id=header.branch_id)
                            source_ids = SalesInvoiceLine.objects.filter(invoice=invoice).values_list("pk", flat=True)
                        else:
                            invoice = get_object_or_404(PurchaseInvoice, pk=invoice_id, status="posted",
                                                        supplier_id=header.supplier_id, branch_id=header.branch_id)
                            source_ids = PurchaseInvoiceLine.objects.filter(invoice=invoice).values_list("pk", flat=True)
                        lines_to_remove = ReturnLine.objects.filter(return_header=header, original_invoice_line_id__in=source_ids)
                        invoice_no, invoice_date = invoice.invoice_no, invoice.invoice_date
                    else:
                        invoice_no = str(request.data.get("external_invoice_no") or "").strip()
                        invoice_date = date.fromisoformat(str(request.data.get("original_invoice_date") or ""))
                        if not invoice_no:
                            raise ValueError("حدد رقم الفاتورة الخارجية المراد حذفها.")
                        lines_to_remove = ReturnLine.objects.filter(
                            return_header=header, original_invoice_line_id__isnull=True,
                            external_invoice_no=invoice_no, original_invoice_date=invoice_date,
                        )
                    removed_ids = remove_lines(lines_to_remove)
                    if not invoice and not header.original_sales_invoice_id and not header.original_purchase_invoice_id and header.external_invoice_no == invoice_no and header.original_invoice_date == invoice_date:
                        remaining = header.lines.order_by("id").first()
                        header.external_invoice_no = remaining.external_invoice_no if remaining else None
                        header.original_invoice_date = (remaining.original_invoice_date if remaining and remaining.original_invoice_date else header.request_date)
                        header.no_invoice_reason = header.no_invoice_reason or "تمت إزالة الفاتورة الخارجية من أمر المرتجع."
                        header.save(update_fields=["external_invoice_no", "original_invoice_date", "no_invoice_reason"])
                    if invoice and header.return_type == "sales" and header.original_sales_invoice_id == invoice.pk:
                        remaining_source = ReturnLine.objects.filter(return_header=header, original_invoice_line_id__isnull=False).values_list("original_invoice_line_id", flat=True)
                        next_invoice_line = SalesInvoiceLine.objects.filter(pk__in=remaining_source).select_related("invoice").first()
                        header.original_sales_invoice = next_invoice_line.invoice if next_invoice_line else None
                        if next_invoice_line:
                            header.original_invoice_date = next_invoice_line.invoice.invoice_date
                            header.external_invoice_no = next_invoice_line.invoice.invoice_no
                        else:
                            remaining = header.lines.order_by("id").first()
                            header.original_invoice_date = (remaining.original_invoice_date if remaining and remaining.original_invoice_date else header.request_date)
                            header.external_invoice_no = remaining.external_invoice_no if remaining else None
                            header.no_invoice_reason = header.no_invoice_reason or "تمت إزالة الفاتورة الأصلية من أمر المرتجع."
                        header.save(update_fields=["original_sales_invoice", "original_invoice_date", "external_invoice_no", "no_invoice_reason"])
                    elif invoice and header.return_type == "purchase" and header.original_purchase_invoice_id == invoice.pk:
                        header.original_purchase_invoice = None
                        remaining = header.lines.order_by("id").first()
                        header.original_invoice_date = (remaining.original_invoice_date if remaining and remaining.original_invoice_date else header.request_date)
                        header.external_invoice_no = remaining.external_invoice_no if remaining else None
                        header.no_invoice_reason = header.no_invoice_reason or "تمت إزالة الفاتورة الأصلية من أمر المرتجع."
                        header.save(update_fields=["original_purchase_invoice", "original_invoice_date", "external_invoice_no", "no_invoice_reason"])
                    AuditLog.objects.create(entity_type="return", entity_id=header.pk, action="invoice_removed",
                                            details={"invoice_id": invoice.pk if invoice else None, "invoice_no": invoice_no,
                                                     "original_invoice_date": str(invoice_date), "line_ids": removed_ids})
                else:
                    line = get_object_or_404(ReturnLine.objects.select_for_update().select_related("item"), pk=int(request.data.get("line_id") or 0), return_header=header)
                    ensure_removable(line)
                    quantity = _decimal(request.data.get("requested_quantity"), "الكمية")
                    if quantity <= 0 or quantity != quantity.to_integral_value():
                        return _error("الكمية يجب أن تكون عددًا صحيحًا أكبر من صفر.")
                    if line.original_invoice_line_id:
                        available = _available_source_quantity(line.original_invoice_line_id, header.return_type) + line.requested_quantity
                        if quantity > available:
                            return _error(f"الكمية تتجاوز المتاح من الفاتورة الأصلية ({available}).")
                    if line.source_customer_return_line_id:
                        source = ReturnLine.objects.select_for_update().get(pk=line.source_customer_return_line_id)
                        reserved = ReturnLine.objects.filter(
                            source_customer_return_line_id=line.source_customer_return_line_id,
                            return_header__return_type="purchase", return_header__supplier_id=header.supplier_id,
                            return_header__status__in=["received", "inspecting", "calculated", "approved", "posted"],
                        ).exclude(pk=line.pk).aggregate(total=Sum(models.F("requested_quantity") - models.F("rejected_quantity"), output_field=models.DecimalField()))["total"] or Decimal("0")
                        eligible = supplier_source_quantity(source, header.supplier_id)
                        if quantity > eligible - reserved:
                            return _error("الكمية تتجاوز المتاح من مرتجع العميل المصدر أو القطع غير مخصصة للمورد.")
                    if line.source_customer_return_line_id and quantity != line.requested_quantity:
                        return _error("لا يمكن تغيير كمية مرتجع المورد دون إعادة اختيار القطع الأصلية؛ احذف السطر وأضفه من جديد.")
                    pieces = list(line.pieces.select_for_update().order_by("id"))
                    supplier_ids = list(line.item.supplier_links.filter(is_active=True).values_list("supplier_id", flat=True))
                    piece_supplier_id = supplier_ids[0] if len(supplier_ids) == 1 else None
                    if quantity < len(pieces):
                        for piece in pieces[int(quantity):]:
                            piece.delete()
                    elif quantity > len(pieces):
                        for _ in range(int(quantity) - len(pieces)):
                            ReturnPieceDetail.objects.create(
                                return_line=line, piece_code=_next_piece_code(header.request_date),
                                original_invoice_line_id=line.original_invoice_line_id,
                                supplier_id=piece_supplier_id,
                            )
                    previous = str(line.requested_quantity)
                    line.requested_quantity = quantity
                    line.save(update_fields=["requested_quantity"])
                    AuditLog.objects.create(entity_type="return", entity_id=header.pk, action="line_quantity_updated",
                                            details={"line_id": line.pk, "previous_quantity": previous, "requested_quantity": str(quantity)})
                return Response(_return_data(header))
            except (TypeError, ValueError, ValidationError, IntegrityError) as exc:
                transaction.set_rollback(True)
                return _error(getattr(exc, "message", str(exc)))
        if set(request.data.keys()) == {"line_id", "external_invoice_no"}:
            try:
                line = ReturnLine.objects.select_for_update().get(pk=int(request.data["line_id"]), return_header=header)
            except (TypeError, ValueError, ReturnLine.DoesNotExist):
                return _error("الصنف المحدد غير موجود داخل أمر المرتجع.")
            if line.original_invoice_line_id:
                return _error("لا يمكن تغيير رقم الفاتورة الأصلية المرتبطة بالصنف.")
            invoice_no = str(request.data.get("external_invoice_no") or "").strip()
            if len(invoice_no) > 60:
                return _error("رقم الفاتورة لا يجب أن يتجاوز 60 حرفًا.")
            previous = line.external_invoice_no
            line.external_invoice_no = invoice_no or None
            line.save(update_fields=["external_invoice_no"])
            AuditLog.objects.create(entity_type="return", entity_id=header.pk, action="updated",
                                    details={"line_id": line.pk, "previous_external_invoice_no": previous,
                                             "external_invoice_no": line.external_invoice_no})
            return Response(_return_data(header))
        if set(request.data.keys()) == {"line_id", "original_invoice_date"}:
            try:
                line = ReturnLine.objects.select_for_update().get(pk=int(request.data["line_id"]), return_header=header)
                if line.original_invoice_line_id:
                    return _error("تاريخ الفاتورة المسجلة يتبع الفاتورة الأصلية ولا يعدل من المرتجع.")
                raw = request.data["original_invoice_date"]
                invoice_date = date.fromisoformat(str(raw))
                if invoice_date > header.request_date:
                    return _error("تاريخ الفاتورة لا يمكن أن يكون بعد تاريخ المرتجع.")
            except (TypeError, ValueError, ReturnLine.DoesNotExist):
                return _error("بيانات الصنف أو تاريخ الفاتورة غير صحيحة.")
            previous = line.original_invoice_date
            line.original_invoice_date = invoice_date
            line.save(update_fields=["original_invoice_date"])
            AuditLog.objects.create(entity_type="return", entity_id=header.pk, action="updated",
                                    details={"line_id": line.pk, "previous_invoice_date": str(previous),
                                             "invoice_date": str(invoice_date)})
            return Response(_return_data(header))
        if not request.data or set(request.data.keys()) != {"notes"}:
            return _error("يسمح هذا التعديل بتغيير الملاحظات فقط.")
        value = request.data["notes"]
        if value is not None and not isinstance(value, str):
            return _error("الملاحظات يجب أن تكون نصًا.")
        previous = header.notes
        header.notes = value
        header.save(update_fields=["notes"])
        AuditLog.objects.create(entity_type="return", entity_id=header.pk, action="updated",
                                details={"fields": ["notes"], "previous_notes": previous, "notes": value})
        return Response(_return_data(header))


class ReturnActionAPIView(APIView):
    permission_classes = [RMSRolePermission]

    def post(self, request, return_id, action):
        try:
            header = get_object_or_404(ReturnHeader, pk=return_id)
            if action == "correct":
                if not request.user.is_superuser:
                    return _error("تصحيح المرتجع المرحّل متاح لمدير النظام فقط.", 403)
                changes = request.data.get("changes")
                if not isinstance(changes, dict):
                    return _error("بيانات التصحيح غير صالحة.")
                normalized_changes = {}
                for raw_line_id, values in changes.items():
                    if (
                        not isinstance(raw_line_id, str)
                        or not raw_line_id.isascii()
                        or not raw_line_id.isdigit()
                        or int(raw_line_id) <= 0
                    ):
                        return _error("معرّف صنف التصحيح غير صالح.")
                    line_id = int(raw_line_id)
                    if line_id in normalized_changes:
                        return _error("معرّفات أصناف التصحيح مكررة أو غير صالحة.")
                    normalized_changes[line_id] = values
                reason = request.data.get("reason")
                request_key = request.data.get("request_key")
                has_piece_set_ops = any(
                    isinstance(values, dict)
                    and ("add_pieces" in values or "delete_piece_ids" in values)
                    for values in normalized_changes.values()
                )
                if has_piece_set_ops:
                    result = correct_posted_return_piece_set(
                        return_id=header.pk, changes=normalized_changes,
                        reason=reason, actor_id=request.user.pk, request_key=request_key,
                    )
                else:
                    result = correct_posted_return(
                        return_id=header.pk, changes=normalized_changes,
                        reason=reason, actor_id=request.user.pk, request_key=request_key,
                    )
                return Response({"status": result.status})
            if action == "reverse":
                if not request.user.is_superuser:
                    return _error("عكس المرتجع المرحّل متاح لمدير النظام فقط.", 403)
                result = reverse_posted_return(return_id=header.pk, reason=request.data.get("reason"), actor_id=request.user.pk)
                return Response({"status": result.status})
            if action == "inspect":
                if "pieces" in request.data:
                    line = inspect_return_pieces(return_id=header.pk, line_id=int(request.data["line_id"]), pieces=request.data["pieces"])
                    return Response({"line_id": line.pk, "accepted_quantity": str(line.accepted_quantity), "rejected_quantity": str(line.rejected_quantity)})
                if ReturnPieceDetail.objects.filter(return_line_id=int(request.data["line_id"]), return_line__return_header=header).exists():
                    return _error("يجب فحص القطع المسجلة فرديًا.")
                line = inspect_return_line(
                    return_id=header.pk, line_id=int(request.data["line_id"]),
                    accepted_quantity=_decimal(request.data["accepted_quantity"], "الكمية المقبولة"),
                    rejected_quantity=_decimal(request.data["rejected_quantity"], "الكمية المرفوضة"),
                    rejection_reason=str(request.data.get("rejection_reason", "")),
                )
                return Response({"line_id": line.pk, "accepted_quantity": str(line.accepted_quantity),
                                 "rejected_quantity": str(line.rejected_quantity)})
            if action == "calculate":
                manual = request.data.get("manual_inputs", {})
                calculation_date = date.fromisoformat(str(request.data["calculation_date"])) if request.data.get("calculation_date") else None
                results = calculate_return(return_id=header.pk, manual_inputs=manual, calculation_date=calculation_date)
                return Response({"status": "calculated", "lines": [{
                    "return_line_id": x.return_line_id, "accepted_gross": str(x.accepted_gross),
                    "consumption_amount": str(x.consumption_amount), "customer_due": str(x.customer_due),
                    "applied_tier": x.applied_tier, "elapsed_months": x.elapsed_months,
                } for x in results]})
            if action == "approve":
                result = approve_return(return_id=header.pk)
                return Response({"status": result.status})
            if action == "post":
                result = post_return(return_id=header.pk, idempotency_key=str(request.data.get("idempotency_key", "")))
                return Response({"status": result.status, "posted_at": result.posted_at.isoformat() if result.posted_at else None})
            return _error("الإجراء المطلوب غير معروف.", 404)
        except (KeyError, TypeError, ValueError, ValidationError, IntegrityError) as exc:
            return _error(getattr(exc, "message", str(exc)))



class ReturnSettlementAPIView(APIView):
    permission_classes = [RMSRolePermission]

    def get(self, request):
        return_id = request.query_params.get("return_id")
        if return_id:
            try:
                return_id = int(return_id)
                if return_id <= 0:
                    raise ValueError
            except (TypeError, ValueError):
                return _error("معرف المرتجع غير صحيح.")
            header = get_object_or_404(ReturnHeader.objects.select_related("customer"), pk=return_id)
            if header.return_type != "sales":
                return _error("تسوية النقد والبضاعة البديلة متاحة لمرتجعات المبيعات فقط.")
            due = ReturnCalculation.objects.filter(
                return_line__return_header=header
            ).aggregate(total=Sum("customer_due"))["total"] or Decimal("0")
            return Response({
                "return_id": header.pk, "return_no": header.return_no,
                "branch_id": header.branch_id,
                "customer_id": header.customer_id,
                "customer_name": header.customer.name if header.customer_id else "",
                "status": header.status, "entitlement_amount": str(due),
                "available_credit": str(customer_available_credit(customer_id=header.customer_id)),
                "settlement": get_return_settlement(return_id=header.pk),
            })

        rows = ReturnHeader.objects.filter(
            return_type="sales", status="posted"
        ).select_related("customer").order_by("-posted_at", "-id")[:300]
        result = []
        for header in rows:
            due = ReturnCalculation.objects.filter(
                return_line__return_header=header
            ).aggregate(total=Sum("customer_due"))["total"] or Decimal("0")
            settlement = get_return_settlement(return_id=header.pk)
            result.append({
                "return_id": header.pk, "return_no": header.return_no,
                "customer_id": header.customer_id,
                "customer_name": header.customer.name if header.customer_id else "",
                "posted_at": header.posted_at.isoformat() if header.posted_at else None,
                "entitlement_amount": str(due),
                "settled": settlement is not None,
                "settlement_no": settlement["voucher_no"] if settlement else None,
                "cash_amount": settlement["cash_amount"] if settlement else "0.00",
                "goods_amount": settlement["goods_amount"] if settlement else "0.00",
                "remaining_credit": settlement["remaining_credit"] if settlement else str(due),
            })
        return Response(result)

    def post(self, request):
        try:
            return_id = int(request.data.get("return_id") or 0)
            if return_id <= 0:
                return _error("حدد المرتجع المطلوب تسويته.")
            goods_lines = request.data.get("goods_lines") or []
            if not isinstance(goods_lines, list) or any(not isinstance(line, dict) for line in goods_lines):
                return _error("بنود البضاعة البديلة غير صحيحة.")
            result = create_return_settlement(
                return_id=return_id,
                cash_amount=_decimal(request.data.get("cash_amount", "0"), "المبلغ النقدي"),
                financial_account_id=(
                    int(request.data["financial_account_id"])
                    if request.data.get("financial_account_id") not in (None, "") else None
                ),
                goods_lines=goods_lines,
                idempotency_key=str(request.data.get("idempotency_key", "")),
            )
            return Response(result, status=201)
        except (KeyError, TypeError, ValueError, ValidationError, IntegrityError) as exc:
            return _error(getattr(exc, "message", str(exc)))


class CustomerCreditAPIView(APIView):
    permission_classes = [RMSRolePermission]

    def get(self, request, customer_id):
        customer = get_object_or_404(Customer, pk=customer_id)
        transactions = list(
            CustomerBalanceTransaction.objects.filter(customer_id=customer.pk)
            .select_related("return_header")
            .order_by("created_at", "pk")
        )
        transaction_ids = [row.pk for row in transactions]
        usages = {
            row.balance_transaction_id: row
            for row in CustomerCreditUsage.objects.filter(balance_transaction_id__in=transaction_ids)
        }
        refunds = {
            row.balance_transaction_id: row
            for row in CustomerRefund.objects.filter(balance_transaction_id__in=transaction_ids)
        }
        labels = {
            "return_credit": "إضافة رصيد من مرتجع مبيعات",
            "purchase_use": "استخدام الرصيد في شراء",
            "cash_refund": "استرداد نقدي للعميل",
            "adjustment": "تسوية يدوية",
            "reversal": "عكس حركة",
        }
        # Opening receivable balance is shown separately; the credit statement starts at zero.
        running_balance = Decimal("0.00")
        movement_rows = []
        for row in transactions:
            signed_amount = Decimal(row.amount) * row.direction
            running_balance += signed_amount
            usage = usages.get(row.pk)
            refund = refunds.get(row.pk)
            movement_rows.append({
                "id": row.pk,
                "created_at": row.created_at.isoformat() if row.created_at else None,
                "transaction_type": row.transaction_type,
                "description": labels.get(row.transaction_type, row.transaction_type),
                "amount": str(row.amount),
                "direction": row.direction,
                "signed_amount": str(signed_amount),
                "balance_after": str(running_balance),
                "reference_no": row.reference_no,
                "notes": row.notes,
                "return_no": row.return_header.return_no if row.return_header_id else None,
                "document_reference": usage.document_reference if usage else None,
                "refund_no": refund.refund_no if refund else None,
                "payment_method": refund.payment_method if refund else None,
            })
        return Response({
            "customer_id": customer.pk,
            "customer": customer.name,
            "opening_balance": str(customer.opening_balance),
            "available_credit": str(customer_available_credit(customer_id=customer.pk)),
            "transactions": movement_rows,
        })

    def post(self, request, customer_id):
        get_object_or_404(Customer, pk=customer_id)
        try:
            operation = request.data.get("operation")
            if operation == "use":
                result = use_customer_credit(
                    customer_id=customer_id, amount=_decimal(request.data.get("amount"), "المبلغ"),
                    document_reference=str(request.data.get("document_reference", "")),
                    idempotency_key=str(request.data.get("idempotency_key", "")),
                )
                return Response({"usage_id": result.pk, "amount": str(result.amount)})
            if operation == "refund":
                result = refund_customer_credit(
                    customer_id=customer_id, amount=_decimal(request.data.get("amount"), "المبلغ"),
                    refund_no=str(request.data.get("refund_no") or _next_document_number("customer_refund")),
                    payment_method=str(request.data.get("payment_method", "")),
                    financial_account_id=int(request.data.get("financial_account_id") or 0) or None,
                    idempotency_key=str(request.data.get("idempotency_key", "")),
                )
                return Response({"refund_id": result.pk, "refund_no": result.refund_no, "amount": str(result.amount)})
            return _error("العملية يجب أن تكون use أو refund.")
        except (KeyError, TypeError, ValueError, ValidationError, IntegrityError) as exc:
            return _error(getattr(exc, "message", str(exc)))


class SupplierCreditAPIView(APIView):
    permission_classes = [RMSRolePermission]

    def get(self, request, supplier_id):
        supplier = get_object_or_404(Supplier, pk=supplier_id)
        return Response({
            "supplier_id": supplier.pk, "supplier": supplier.name,
            "available_credit": str(supplier_available_credit(supplier_id=supplier.pk)),
        })

    def post(self, request, supplier_id):
        get_object_or_404(Supplier, pk=supplier_id)
        try:
            operation = request.data.get("operation")
            if operation == "use":
                result = use_supplier_credit(
                    supplier_id=supplier_id, amount=_decimal(request.data.get("amount"), "المبلغ"),
                    document_reference=str(request.data.get("document_reference", "")),
                    idempotency_key=str(request.data.get("idempotency_key", "")),
                )
                return Response({"settlement_id": result.pk, "amount": str(result.amount)})
            if operation == "refund":
                result = receive_supplier_credit_settlement(
                    supplier_id=supplier_id,
                    cash_amount=_decimal(request.data.get("amount"), "المبلغ"),
                    payment_method=str(request.data.get("payment_method", "")),
                    financial_account_id=int(request.data.get("financial_account_id") or 0) or None,
                    document_reference=str(request.data.get("document_reference") or request.data.get("refund_no") or _next_document_number("supplier_refund")),
                    goods_lines=[],
                    idempotency_key=str(request.data.get("idempotency_key", "")),
                )
                return Response({"refund_id": result["cash_refund_id"], "refund_no": result["document_reference"] + "-CASH", "amount": result["cash_amount"], "financial_account_id": result["financial_account_id"]})
            if operation == "receive_settlement":
                result = receive_supplier_credit_settlement(
                    supplier_id=supplier_id,
                    cash_amount=_decimal(request.data.get("cash_amount", "0"), "المبلغ النقدي"),
                    payment_method=str(request.data.get("payment_method", "")),
                    financial_account_id=int(request.data.get("financial_account_id") or 0) or None,
                    document_reference=str(request.data.get("document_reference", "")),
                    goods_lines=request.data.get("goods_lines") or [],
                    idempotency_key=str(request.data.get("idempotency_key", "")),
                )
                return Response(result)
            return _error("العملية يجب أن تكون use أو refund أو receive_settlement.")
        except (KeyError, TypeError, ValueError, ValidationError, IntegrityError) as exc:
            return _error(getattr(exc, "message", str(exc)))



def _query_date(request, key):
    value = request.query_params.get(key, "").strip()
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ValidationError(f"تاريخ {key} غير صحيح. استخدم YYYY-MM-DD.")


def _query_int(request, key):
    value = request.query_params.get(key, "").strip()
    if not value:
        return None
    try:
        parsed = int(value)
    except ValueError:
        raise ValidationError(f"قيمة {key} غير صحيحة.")
    if parsed <= 0:
        raise ValidationError(f"قيمة {key} يجب أن تكون رقمًا موجبًا.")
    return parsed


class StockInquiryAPIView(APIView):
    permission_classes = [RMSRolePermission]

    def get(self, request):
        try:
            clauses, params = [], []
            branch_id = _query_int(request, "branch_id")
            warehouse_id = _query_int(request, "warehouse_id")
            item_id = _query_int(request, "item_id")
            if branch_id:
                clauses.append("sb.branch_id = %s")
                params.append(branch_id)
            if warehouse_id:
                clauses.append("sb.warehouse_id = %s")
                params.append(warehouse_id)
            if item_id:
                clauses.append("sb.item_id = %s")
                params.append(item_id)
            where_sql = " WHERE " + " AND ".join(clauses) if clauses else ""
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT sb.branch_id, b.name AS branch_name, "
                    "sb.warehouse_id, w.name AS warehouse_name, sb.item_id, "
                    "sb.item_code, sb.item_name, sb.on_hand_quantity, i.model, "
                    "sb.stock_value, sb.average_unit_cost "
                    "FROM v_stock_balances sb "
                    "JOIN branches b ON b.id = sb.branch_id "
                    "JOIN warehouses w ON w.id = sb.warehouse_id "
                    "JOIN items i ON i.id = sb.item_id"
                    + where_sql +
                    " ORDER BY b.name, w.name, sb.item_name LIMIT 2000",
                    params,
                )
                rows = cursor.fetchall()
            return Response([{
                "branch_id": row[0], "branch_name": row[1],
                "warehouse_id": row[2], "warehouse_name": row[3],
                "item_id": row[4], "item_code": row[5], "item_name": row[6],
                "on_hand_quantity": str(row[7]), "item_model": row[8],
                "stock_value": str(row[9]), "average_unit_cost": str(row[10]),
            } for row in rows])
        except ValidationError as exc:
            return _error(getattr(exc, "message", str(exc)))


class StockMovementsAPIView(APIView):
    permission_classes = [RMSRolePermission]

    def get(self, request):
        try:
            clauses, params = [], []
            date_from = _query_date(request, "date_from")
            date_to = _query_date(request, "date_to")
            branch_id = _query_int(request, "branch_id")
            warehouse_id = _query_int(request, "warehouse_id")
            item_id = _query_int(request, "item_id")
            if date_from:
                clauses.append("(sm.created_at AT TIME ZONE %s)::date >= %s")
                params.extend([settings.TIME_ZONE, date_from])
            if date_to:
                clauses.append("(sm.created_at AT TIME ZONE %s)::date <= %s")
                params.extend([settings.TIME_ZONE, date_to])
            if date_from and date_to and date_from > date_to:
                return _error("تاريخ البداية يجب ألا يتجاوز تاريخ النهاية.")
            if branch_id:
                clauses.append("w.branch_id = %s")
                params.append(branch_id)
            if warehouse_id:
                clauses.append("sm.warehouse_id = %s")
                params.append(warehouse_id)
            if item_id:
                clauses.append("sm.item_id = %s")
                params.append(item_id)
            where_sql = " WHERE " + " AND ".join(clauses) if clauses else ""
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT sm.id, sm.created_at, sm.movement_type, sm.quantity, "
                    "sm.direction, sm.unit_cost, sm.reference_no, "
                    "i.code, i.name, w.name, (sm.quantity * sm.direction)::numeric(14,3), "
                    "(sm.quantity * sm.unit_cost * sm.direction)::numeric(14,2), i.model "
                    "FROM stock_movements sm "
                    "JOIN items i ON i.id = sm.item_id "
                    "JOIN warehouses w ON w.id = sm.warehouse_id "
                    "JOIN branches b ON b.id = w.branch_id"
                    + where_sql +
                    " ORDER BY sm.created_at DESC, sm.id DESC LIMIT 500",
                    params,
                )
                rows = cursor.fetchall()
            return Response([{
                "id": row[0], "created_at": row[1].isoformat(),
                "movement_type": row[2], "quantity": str(row[3]),
                "direction": row[4], "unit_cost": str(row[5]),
                "reference_no": row[6], "item_code": row[7], "item_name": row[8],
                "warehouse_name": row[9], "signed_quantity": str(row[10]),
                "movement_value": str(row[11]), "item_model": row[12],
            } for row in rows])
        except ValidationError as exc:
            return _error(getattr(exc, "message", str(exc)))


class ReturnsReportAPIView(APIView):
    permission_classes = [RMSRolePermission]

    def get(self, request):
        try:
            clauses, params = [], []
            date_from = _query_date(request, "date_from")
            date_to = _query_date(request, "date_to")
            return_type = request.query_params.get("return_type", "").strip()
            status = request.query_params.get("status", "").strip()
            branch_id = _query_int(request, "branch_id")
            if date_from:
                clauses.append("rh.request_date >= %s")
                params.append(date_from)
            if date_to:
                clauses.append("rh.request_date <= %s")
                params.append(date_to)
            if date_from and date_to and date_from > date_to:
                return _error("تاريخ البداية يجب ألا يتجاوز تاريخ النهاية.")
            if branch_id:
                clauses.append("rh.branch_id = %s")
                params.append(branch_id)
            if return_type:
                if return_type not in ("sales", "purchase"):
                    return _error("نوع المرتجع يجب أن يكون sales أو purchase.")
                clauses.append("rh.return_type = %s")
                params.append(return_type)
            if status:
                if status not in ("received", "inspecting", "calculated", "approved", "posted", "rejected", "cancelled"):
                    return _error("حالة المرتجع غير صحيحة.")
                clauses.append("rh.status = %s")
                params.append(status)
            where_sql = " WHERE " + " AND ".join(clauses) if clauses else ""
            joins = (
                " FROM return_headers rh "
                "LEFT JOIN return_lines rl ON rl.return_id = rh.id "
                "LEFT JOIN return_calculations rc ON rc.return_line_id = rl.id "
                "LEFT JOIN branches b ON b.id = rh.branch_id "
                "LEFT JOIN customers c ON c.id = rh.customer_id "
                "LEFT JOIN suppliers s ON s.id = rh.supplier_id"
            )
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT COUNT(DISTINCT rh.id), "
                    "COALESCE(SUM(rl.accepted_quantity),0), "
                    "COALESCE(SUM(rl.rejected_quantity),0), "
                    "COALESCE(SUM(CASE WHEN rh.return_type='sales' THEN rc.customer_due ELSE 0 END),0), "
                    "COALESCE(SUM(CASE WHEN rh.return_type='sales' THEN rc.consumption_amount ELSE 0 END),0), "
                    "COALESCE(SUM(CASE WHEN rh.return_type='purchase' THEN rl.accepted_quantity * rl.original_unit_price ELSE 0 END),0)"
                    + joins + where_sql,
                    params,
                )
                summary = cursor.fetchone()
                cursor.execute(
                    "SELECT rh.id, rh.return_no, rh.return_type, rh.status, rh.request_date, "
                    "COALESCE(c.name, s.name, ''), b.name, "
                    "COALESCE(SUM(rl.accepted_quantity),0), "
                    "COALESCE(SUM(rl.rejected_quantity),0), "
                    "COALESCE(SUM(CASE WHEN rh.return_type='sales' THEN rc.customer_due ELSE 0 END),0), "
                    "COALESCE(SUM(CASE WHEN rh.return_type='sales' THEN rc.consumption_amount ELSE 0 END),0), "
                    "COALESCE(SUM(CASE WHEN rh.return_type='purchase' THEN rl.accepted_quantity * rl.original_unit_price ELSE 0 END),0)"
                    + joins + where_sql +
                    " GROUP BY rh.id, rh.return_no, rh.return_type, rh.status, rh.request_date, c.name, s.name, b.name "
                    "ORDER BY rh.request_date DESC, rh.id DESC LIMIT 1000",
                    params,
                )
                rows = cursor.fetchall()
            return Response({
                "summary": {
                    "total_returns": summary[0],
                    "accepted_quantity": str(summary[1]),
                    "rejected_quantity": str(summary[2]),
                    "customer_due": str(summary[3]),
                    "consumption_total": str(summary[4]),
                    "supplier_credit_total": str(summary[5]),
                },
                "rows": [{
                    "id": row[0], "return_no": row[1], "return_type": row[2],
                    "status": row[3], "request_date": row[4].isoformat(),
                    "party_name": row[5], "branch_name": row[6],
                    "accepted_quantity": str(row[7]), "rejected_quantity": str(row[8]),
                    "customer_due": str(row[9]), "consumption_total": str(row[10]),
                    "supplier_credit_total": str(row[11]),
                } for row in rows],
            })
        except ValidationError as exc:
            return _error(getattr(exc, "message", str(exc)))


class DashboardAPIView(APIView):
    permission_classes = [RMSRolePermission]

    def get(self, request):
        with connection.cursor() as cursor:
            cursor.execute("SELECT COUNT(*) FROM return_headers WHERE status='received'")
            received = cursor.fetchone()[0]
            cursor.execute("SELECT COUNT(*) FROM return_headers WHERE status='inspecting'")
            inspecting = cursor.fetchone()[0]
            cursor.execute("SELECT COALESCE(SUM(customer_due),0) FROM return_calculations rc JOIN return_lines rl ON rl.id=rc.return_line_id JOIN return_headers rh ON rh.id=rl.return_id WHERE rh.return_type='sales' AND rh.status IN ('calculated','approved')")
            pending_due = cursor.fetchone()[0]
            cursor.execute("SELECT COALESCE(SUM(available_credit),0) FROM v_customer_credit_balances")
            credit_total = cursor.fetchone()[0]
            cursor.execute("SELECT COALESCE(SUM(available_credit),0) FROM v_supplier_credit_balances")
            supplier_credit_total = cursor.fetchone()[0]
        return Response({
            "received_returns": received, "inspecting_returns": inspecting,
            "pending_customer_due": str(pending_due), "customer_credit_total": str(credit_total),
            "supplier_credit_total": str(supplier_credit_total),
        })


class FinancialAccountsAPIView(APIView):
    permission_classes = [RMSRolePermission]

    def get(self, request):
        include_inactive = request.query_params.get("include_inactive") == "1"
        sql = "SELECT account_id, code, name, account_type, currency_code, balance, is_active FROM v_financial_account_balances"
        if not include_inactive:
            sql += " WHERE is_active = TRUE"
        sql += " ORDER BY account_type, name"
        with connection.cursor() as cursor:
            cursor.execute(sql)
            rows = cursor.fetchall()
        return Response([{
            "id": row[0], "code": row[1], "name": row[2], "account_type": row[3],
            "currency_code": row[4], "balance": str(row[5]), "is_active": row[6],
        } for row in rows])

    def post(self, request):
        try:
            name = str(request.data.get("name", "")).strip()
            account_type = str(request.data.get("account_type", ""))
            currency_code = str(request.data.get("currency_code", "EGP")).upper()
            opening_balance = _decimal(request.data.get("opening_balance", "0"), "الرصيد الافتتاحي").quantize(Decimal("0.01"))
            if not name:
                return _error("اسم الحساب مطلوب.")
            if account_type not in ("cash", "bank"):
                return _error("نوع الحساب يجب أن يكون خزينة أو بنك.")
            if len(currency_code) != 3:
                return _error("رمز العملة يجب أن يتكون من 3 أحرف.")
            if opening_balance < 0:
                return _error("الرصيد الافتتاحي لا يمكن أن يكون سالبًا.")
            with transaction.atomic():
                code = str(request.data.get("code", "")).strip() or _next_document_number("financial_account")
                with connection.cursor() as cursor:
                    cursor.execute(
                        """
                        INSERT INTO financial_accounts
                          (code, name, account_type, currency_code, opening_balance)
                        VALUES (%s, %s, %s, %s, %s)
                        RETURNING id
                        """,
                        [code, name, account_type, currency_code, opening_balance],
                    )
                    account_id = cursor.fetchone()[0]
                AuditLog.objects.create(
                    entity_type="financial_account", entity_id=account_id, action="created",
                    details={"code": code, "name": name, "account_type": account_type,
                             "currency_code": currency_code, "opening_balance": str(opening_balance)},
                )
            return Response({"id": account_id, "code": code, "name": name,
                             "account_type": account_type, "currency_code": currency_code,
                             "balance": str(opening_balance), "is_active": True}, status=201)
        except (TypeError, ValueError, ValidationError, IntegrityError) as exc:
            return _error(getattr(exc, "message", "تعذر إنشاء الحساب. تأكد من عدم تكرار الكود."))

    def patch(self, request, account_id):
        active = request.data.get("is_active")
        if not isinstance(active, bool):
            return _error("يمكن تعديل حالة الحساب فقط.")
        try:
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "UPDATE financial_accounts SET is_active = %s WHERE id = %s RETURNING code, name",
                        [active, account_id],
                    )
                    row = cursor.fetchone()
                if not row:
                    return _error("الحساب المالي غير موجود.", 404)
                AuditLog.objects.create(
                    entity_type="financial_account", entity_id=account_id,
                    action="activated" if active else "deactivated",
                    details={"code": row[0], "name": row[1]},
                )
            return Response({"id": account_id, "code": row[0], "name": row[1], "is_active": active})
        except IntegrityError as exc:
            return _error(getattr(exc, "message", "تعذر تعديل حالة الحساب."))


class PartyOpenInvoicesAPIView(APIView):
    permission_classes = [RMSRolePermission]

    def get(self, request):
        party_type = request.query_params.get("type", "customers")
        party_id = request.query_params.get("party_id")
        if not party_id:
            return _error("حدد العميل أو المورد.")
        try:
            party_id = int(party_id)
            if party_id <= 0:
                raise ValueError
        except (TypeError, ValueError):
            return _error("معرف العميل أو المورد غير صحيح.")

        if party_type == "customers":
            get_object_or_404(Customer, pk=party_id)
            sql = """
                SELECT i.id, i.invoice_no, i.invoice_date, COALESCE((SELECT c.new_total FROM invoice_corrections c WHERE c.sales_invoice_id = i.id ORDER BY c.id DESC LIMIT 1), i.total_amount),
                       COALESCE((SELECT c.new_total FROM invoice_corrections c WHERE c.sales_invoice_id = i.id ORDER BY c.id DESC LIMIT 1), i.total_amount) - COALESCE(SUM(a.amount), 0)
                         - COALESCE((SELECT SUM(e.goods_amount) FROM invoice_exchange_settlements e
                                     WHERE e.sales_invoice_id = i.id AND e.status = 'posted'), 0) AS outstanding
                FROM sales_invoices i
                LEFT JOIN party_settlement_allocations a ON a.sales_invoice_id = i.id AND a.settlement_id IN (SELECT id FROM party_settlements WHERE status = 'posted')
                WHERE i.customer_id = %s AND i.status = 'posted'
                GROUP BY i.id
                HAVING COALESCE((SELECT c.new_total FROM invoice_corrections c WHERE c.sales_invoice_id = i.id ORDER BY c.id DESC LIMIT 1), i.total_amount) - COALESCE(SUM(a.amount), 0)
                         - COALESCE((SELECT SUM(e.goods_amount) FROM invoice_exchange_settlements e
                                     WHERE e.sales_invoice_id = i.id AND e.status = 'posted'), 0) > 0
                ORDER BY i.invoice_date, i.id
            """
        elif party_type == "suppliers":
            get_object_or_404(Supplier, pk=party_id)
            sql = """
                SELECT i.id, i.invoice_no, i.invoice_date, COALESCE((SELECT c.new_total FROM invoice_corrections c WHERE c.purchase_invoice_id = i.id ORDER BY c.id DESC LIMIT 1), i.total_amount),
                       COALESCE((SELECT c.new_total FROM invoice_corrections c WHERE c.purchase_invoice_id = i.id ORDER BY c.id DESC LIMIT 1), i.total_amount) - COALESCE(SUM(a.amount), 0)
                         - COALESCE((SELECT SUM(e.goods_amount) FROM invoice_exchange_settlements e
                                     WHERE e.purchase_invoice_id = i.id AND e.status = 'posted'), 0) AS outstanding
                FROM purchase_invoices i
                LEFT JOIN party_settlement_allocations a ON a.purchase_invoice_id = i.id AND a.settlement_id IN (SELECT id FROM party_settlements WHERE status = 'posted')
                WHERE i.supplier_id = %s AND i.status = 'posted'
                GROUP BY i.id
                HAVING COALESCE((SELECT c.new_total FROM invoice_corrections c WHERE c.purchase_invoice_id = i.id ORDER BY c.id DESC LIMIT 1), i.total_amount) - COALESCE(SUM(a.amount), 0)
                         - COALESCE((SELECT SUM(e.goods_amount) FROM invoice_exchange_settlements e
                                     WHERE e.purchase_invoice_id = i.id AND e.status = 'posted'), 0) > 0
                ORDER BY i.invoice_date, i.id
            """
        else:
            return _error("نوع الطرف غير صحيح.")

        with connection.cursor() as cursor:
            cursor.execute(sql, [party_id])
            rows = cursor.fetchall()
        return Response([{
            "invoice_id": row[0], "invoice_no": row[1],
            "invoice_date": row[2].isoformat(),
            "total_amount": str(row[3]), "outstanding": str(row[4]),
        } for row in rows])


class PartySettlementsAPIView(APIView):
    permission_classes = [RMSRolePermission]
    PAYMENT_METHODS = {"cash", "bank_transfer", "cheque", "other"}

    def get(self, request):
        party_type = request.query_params.get("type", "customers")
        if party_type not in ("customers", "suppliers"):
            return _error("نوع الطرف غير صحيح.")
        party_column = "customer_id" if party_type == "customers" else "supplier_id"
        party_table = "customers" if party_type == "customers" else "suppliers"
        db_party_type = "customer" if party_type == "customers" else "supplier"
        party_id = request.query_params.get("party_id")
        sql = f"""
            SELECT s.id, s.voucher_no, s.settlement_date, s.amount,
                   s.payment_method, s.reference_no, s.notes, s.status,
                   fa.code, fa.name,
                   COALESCE(SUM(a.amount), 0) AS allocated_amount,
                   p.code, p.name
            FROM party_settlements s
            JOIN {party_table} p ON p.id = s.{party_column}
            LEFT JOIN financial_accounts fa ON fa.id = s.financial_account_id
            LEFT JOIN party_settlement_allocations a ON a.settlement_id = s.id
            WHERE s.party_type = %s
        """
        params = [db_party_type]
        if party_id:
            try:
                params.append(int(party_id))
            except (TypeError, ValueError):
                return _error("معرف العميل أو المورد غير صحيح.")
            sql += f" AND s.{party_column} = %s"
        sql += " GROUP BY s.id, p.id, fa.id ORDER BY s.settlement_date DESC, s.id DESC LIMIT 200"
        with connection.cursor() as cursor:
            cursor.execute(sql, params)
            rows = cursor.fetchall()
        return Response([{
            "id": row[0], "voucher_no": row[1], "settlement_date": row[2].isoformat(),
            "amount": str(row[3]), "payment_method": row[4], "reference_no": row[5],
            "notes": row[6], "status": row[7], "account_code": row[8], "account_name": row[9],
            "allocated_amount": str(row[10]),
            "unallocated_amount": str(Decimal(row[3]) - Decimal(row[10])),
            "party_code": row[11], "party_name": row[12],
        } for row in rows])

    def post(self, request):
        try:
            data = request.data
            party_type = str(data.get("party_type", ""))
            party_id = _positive_identifier(data.get("party_id"), "العميل أو المورد")
            financial_account_id = _positive_identifier(data.get("financial_account_id"), "الحساب المالي")
            amount = _decimal(data.get("amount"), "المبلغ").quantize(Decimal("0.01"))
            settlement_date = date.fromisoformat(str(data.get("settlement_date") or date.today().isoformat()))
            payment_method = str(data.get("payment_method", ""))
            idempotency_key = str(data.get("idempotency_key", "")).strip()
            allocations = data.get("allocations", [])
            if party_type not in ("customers", "suppliers") or party_id <= 0:
                return _error("بيانات العميل أو المورد غير صحيحة.")
            if financial_account_id <= 0:
                return _error("اختر حساب الخزينة أو البنك.")
            if amount <= 0:
                return _error("قيمة السند يجب أن تكون أكبر من صفر.")
            if payment_method not in self.PAYMENT_METHODS:
                return _error("طريقة الدفع غير صحيحة.")
            if not idempotency_key or len(idempotency_key) > 100:
                return _error("مفتاح منع التكرار مطلوب وبحد أقصى 100 حرف.")
            if not isinstance(allocations, list) or any(not isinstance(item, dict) for item in allocations):
                return _error("توزيعات السند غير صحيحة.")

            normalized = {}
            for item in allocations:
                invoice_id = _positive_identifier(item.get("invoice_id"), "الفاتورة")
                allocated = _decimal(item.get("amount"), "قيمة التوزيع").quantize(Decimal("0.01"))
                if invoice_id <= 0 or allocated <= 0:
                    return _error("كل توزيع يجب أن يحتوي على فاتورة ومبلغ موجب.")
                normalized[invoice_id] = normalized.get(invoice_id, Decimal("0.00")) + allocated
            allocation_total = sum(normalized.values(), Decimal("0.00"))
            if allocation_total > amount:
                return _error("إجمالي التوزيع لا يمكن أن يتجاوز قيمة السند.")

            party_column = "customer_id" if party_type == "customers" else "supplier_id"
            db_party_type = "customer" if party_type == "customers" else "supplier"
            settlement_type = "receipt" if party_type == "customers" else "payment"
            sequence_key = "customer_receipt" if party_type == "customers" else "supplier_payment"
            fingerprint_data = {
                "party_type": party_type, "party_id": party_id, "financial_account_id": financial_account_id, "amount": str(amount),
                "settlement_date": settlement_date.isoformat(), "payment_method": payment_method,
                "reference_no": str(data.get("reference_no", "")),
                "notes": str(data.get("notes", "")),
                "allocations": [{"invoice_id": key, "amount": str(value)} for key, value in sorted(normalized.items())],
            }
            fingerprint = hashlib.sha256(json.dumps(
                fingerprint_data, sort_keys=True, ensure_ascii=False
            ).encode("utf-8")).hexdigest()

            with transaction.atomic():
                existing = None
                with connection.cursor() as cursor:
                    cursor.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", [idempotency_key])
                    cursor.execute(
                        "SELECT id, voucher_no, request_fingerprint, status FROM party_settlements WHERE idempotency_key = %s",
                        [idempotency_key],
                    )
                    existing = cursor.fetchone()
                if existing:
                    if existing[2] != fingerprint:
                        return _error("مفتاح منع التكرار مستخدم مسبقًا لبيانات سند مختلفة.", 409)
                    return Response({"id": existing[0], "voucher_no": existing[1],
                                     "amount": str(amount), "allocated_amount": str(allocation_total),
                                     "unallocated_amount": str(amount - allocation_total),
                                     "status": existing[3]}, status=200)

                if party_type == "customers":
                    get_object_or_404(Customer, pk=party_id)
                else:
                    get_object_or_404(Supplier, pk=party_id)

                with connection.cursor() as cursor:
                    cursor.execute(
                        "SELECT account_type, currency_code FROM financial_accounts WHERE id = %s AND is_active = TRUE FOR UPDATE",
                        [financial_account_id],
                    )
                    account_row = cursor.fetchone()
                if not account_row:
                    raise ValidationError("حساب الخزينة أو البنك غير موجود أو متوقف.")
                if payment_method == "cash" and account_row[0] != "cash":
                    raise ValidationError("طريقة الدفع نقدي وتتطلب اختيار حساب خزينة.")
                if payment_method in ("bank_transfer", "cheque") and account_row[0] != "bank":
                    raise ValidationError("التحويل البنكي أو الشيك يتطلب اختيار حساب بنكي.")
                if account_row[1] != "EGP":
                    raise ValidationError("حاليًا يجب أن تكون عملة حساب السند EGP؛ دعم التسويات متعددة العملات يحتاج أسعار صرف معتمدة.")
                if party_type == "suppliers":
                    # Supplier payments are cash outflows; serialize and validate against
                    # the locked account's current balance before creating the voucher.
                    with connection.cursor() as cursor:
                        cursor.execute(
                            "SELECT balance FROM v_financial_account_balances WHERE account_id = %s",
                            [financial_account_id],
                        )
                        balance_row = cursor.fetchone()
                    if not balance_row or Decimal(balance_row[0]) < amount:
                        raise ValidationError("رصيد الخزينة أو البنك غير كافٍ لصرف سند المورد.")

                invoice_table = "sales_invoices" if party_type == "customers" else "purchase_invoices"
                invoice_party_column = party_column
                allocation_column = "sales_invoice_id" if party_type == "customers" else "purchase_invoice_id"
                for invoice_id, allocated in sorted(normalized.items()):
                    with connection.cursor() as cursor:
                        cursor.execute(
                            f"SELECT total_amount FROM {invoice_table} "
                            f"WHERE id = %s AND {invoice_party_column} = %s AND status = 'posted' FOR UPDATE",
                            [invoice_id, party_id],
                        )
                        invoice_row = cursor.fetchone()
                        if not invoice_row:
                            raise ValidationError("إحدى الفواتير غير موجودة أو لا تخص الطرف المحدد أو غير مرحلة.")
                        cursor.execute(
                            f"SELECT COALESCE(SUM(a.amount), 0) FROM party_settlement_allocations a "
                            f"JOIN party_settlements s ON s.id = a.settlement_id AND s.status = 'posted' "
                            f"WHERE a.{allocation_column} = %s",
                            [invoice_id],
                        )
                        already_allocated = Decimal(cursor.fetchone()[0])
                        # The invoice row is locked, so correction posting and settlement
                        # allocation cannot race while the effective balance is calculated.
                        cursor.execute(
                            f"SELECT COALESCE((SELECT new_total FROM invoice_corrections "
                            f"WHERE {allocation_column} = %s ORDER BY id DESC LIMIT 1), %s), "
                            f"COALESCE((SELECT SUM(goods_amount) FROM invoice_exchange_settlements "
                            f"WHERE {allocation_column} = %s AND status = 'posted'), 0)",
                            [invoice_id, invoice_row[0], invoice_id],
                        )
                        effective_total, exchanged_goods = cursor.fetchone()
                        outstanding = Decimal(effective_total) - already_allocated - Decimal(exchanged_goods)
                        if allocated > outstanding:
                            raise ValidationError(
                                f"التوزيع على الفاتورة رقم {invoice_id} يتجاوز المتبقي ({outstanding})."
                            )

                voucher_no = _next_document_number(sequence_key)
                with connection.cursor() as cursor:
                    cursor.execute(
                        """
                        INSERT INTO party_settlements
                          (voucher_no, party_type, customer_id, supplier_id, settlement_type, financial_account_id,
                           amount, payment_method, settlement_date, reference_no, notes,
                           idempotency_key, request_fingerprint)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        RETURNING id
                        """,
                        [voucher_no, db_party_type,
                         party_id if party_type == "customers" else None,
                         party_id if party_type == "suppliers" else None,
                         settlement_type, financial_account_id, amount, payment_method, settlement_date,
                         str(data.get("reference_no", "")), str(data.get("notes", "")),
                         idempotency_key, fingerprint],
                    )
                    settlement_id = cursor.fetchone()[0]
                    cursor.execute(
                        """
                        INSERT INTO invoice_party_ledger
                          (party_type, customer_id, supplier_id, transaction_type,
                           debit, credit, reference_no, idempotency_key)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                        """,
                        [db_party_type,
                         party_id if party_type == "customers" else None,
                         party_id if party_type == "suppliers" else None,
                         settlement_type,
                         amount if party_type == "suppliers" else Decimal("0.00"),
                         amount if party_type == "customers" else Decimal("0.00"),
                         voucher_no, f"settlement:{idempotency_key}"],
                    )
                    cursor.execute(
                        """
                        INSERT INTO financial_account_transactions
                          (account_id, settlement_id, transaction_type, direction,
                           amount, reference_no, idempotency_key)
                        VALUES (%s, %s, %s, %s, %s, %s, %s)
                        """,
                        [financial_account_id, settlement_id,
                         "customer_receipt" if party_type == "customers" else "supplier_payment",
                         1 if party_type == "customers" else -1, amount,
                         voucher_no, f"settlement-cash:{settlement_id}"],
                    )
                    for invoice_id, allocated in sorted(normalized.items()):
                        cursor.execute(
                            f"INSERT INTO party_settlement_allocations "
                            f"(settlement_id, {allocation_column}, amount) VALUES (%s, %s, %s)",
                            [settlement_id, invoice_id, allocated],
                        )
                AuditLog.objects.create(
                    entity_type="party_settlement", entity_id=settlement_id,
                    action="posted",
                    details={"voucher_no": voucher_no, "party_type": db_party_type,
                             "party_id": party_id, "financial_account_id": financial_account_id,
                             "amount": str(amount), "allocated_amount": str(allocation_total)},
                )
            return Response({
                "id": settlement_id, "voucher_no": voucher_no, "amount": str(amount),
                "allocated_amount": str(allocation_total),
                "unallocated_amount": str(amount - allocation_total), "status": "posted",
            }, status=201)
        except (KeyError, TypeError, ValueError, ValidationError, IntegrityError) as exc:
            return _error(getattr(exc, "message", str(exc)))


class PartySettlementReverseAPIView(APIView):
    permission_classes = [RMSRolePermission]

    def post(self, request, settlement_id):
        try:
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        """
                        SELECT voucher_no, party_type, customer_id, supplier_id, amount, status, financial_account_id
                        FROM party_settlements WHERE id = %s FOR UPDATE
                        """,
                        [settlement_id],
                    )
                    row = cursor.fetchone()
                    if not row:
                        return _error("سند القبض أو الصرف غير موجود.", 404)
                    voucher_no, party_type, customer_id, supplier_id, amount, status, financial_account_id = row
                    if status == "reversed":
                        return Response({"id": settlement_id, "voucher_no": voucher_no, "status": "reversed"}, status=200)
                    cursor.execute(
                        """
                        INSERT INTO invoice_party_ledger
                          (party_type, customer_id, supplier_id, transaction_type,
                           debit, credit, reference_no, idempotency_key)
                        VALUES (%s, %s, %s, 'reversal', %s, %s, %s, %s)
                        ON CONFLICT (idempotency_key) DO NOTHING
                        """,
                        [party_type, customer_id, supplier_id,
                         amount if party_type == "customer" else Decimal("0.00"),
                         amount if party_type == "supplier" else Decimal("0.00"),
                         f"REV-{voucher_no}", f"settlement-reversal:{settlement_id}"],
                    )
                    if financial_account_id:
                        cursor.execute(
                            "SELECT id FROM financial_accounts WHERE id = %s FOR UPDATE",
                            [financial_account_id],
                        )
                        account_row = cursor.fetchone()
                        if not account_row:
                            raise ValidationError("الحساب المالي المرتبط بالسند غير موجود.")
                        if party_type == "customer":
                            cursor.execute(
                                "SELECT balance FROM v_financial_account_balances WHERE account_id = %s",
                                [financial_account_id],
                            )
                            balance_row = cursor.fetchone()
                            if not balance_row or Decimal(balance_row[0]) < Decimal(amount):
                                raise ValidationError("رصيد الخزينة أو البنك غير كافٍ لعكس سند القبض.")
                        cursor.execute(
                            """
                            INSERT INTO financial_account_transactions
                              (account_id, settlement_id, transaction_type, direction,
                               amount, reference_no, idempotency_key)
                            VALUES (%s, %s, 'reversal', %s, %s, %s, %s)
                            ON CONFLICT (idempotency_key) DO NOTHING
                            """,
                            [financial_account_id, settlement_id,
                             -1 if party_type == "customer" else 1, amount,
                             f"REV-{voucher_no}", f"settlement-cash-reversal:{settlement_id}"],
                        )
                    cursor.execute(
                        "UPDATE party_settlements SET status = 'reversed', reversed_at = %s WHERE id = %s",
                        [timezone.now(), settlement_id],
                    )
                AuditLog.objects.create(
                    entity_type="party_settlement", entity_id=settlement_id,
                    action="reversed",
                    details={"voucher_no": voucher_no, "amount": str(amount)},
                )
            return Response({"id": settlement_id, "voucher_no": voucher_no, "status": "reversed"}, status=200)
        except (IntegrityError, ValidationError) as exc:
            return _error(getattr(exc, "message", str(exc)))


class PartyLedgerStatementAPIView(APIView):
    """Detailed posted subledger activity for one customer or supplier."""
    permission_classes = [RMSRolePermission]

    def get(self, request):
        party_type = request.query_params.get("type", "customers")
        party_id = request.query_params.get("party_id")
        if not party_id:
            return _error("حدد العميل أو المورد لعرض كشف الحساب.")
        if party_type == "customers":
            party_column = "customer_id"
            invoice_join = "LEFT JOIN sales_invoices si ON si.id = l.sales_invoice_id"
            invoice_select = "si.invoice_no"
        elif party_type == "suppliers":
            party_column = "supplier_id"
            invoice_join = "LEFT JOIN purchase_invoices pi ON pi.id = l.purchase_invoice_id"
            invoice_select = "pi.invoice_no"
        else:
            return _error("نوع كشف الحساب غير صحيح.")
        try:
            int(party_id)
        except (TypeError, ValueError):
            return _error("معرف العميل أو المورد غير صحيح.")
        sql = f"""
            SELECT l.id, l.transaction_type, l.debit, l.credit,
                   l.reference_no, l.created_at, {invoice_select} AS invoice_no
            FROM invoice_party_ledger l
            {invoice_join}
            WHERE l.party_type = %s AND l.{party_column} = %s
            ORDER BY l.created_at, l.id
        """
        with connection.cursor() as cursor:
            cursor.execute(sql, [ "customer" if party_type == "customers" else "supplier", int(party_id) ])
            columns = [column[0] for column in cursor.description]
            rows = [dict(zip(columns, row)) for row in cursor.fetchall()]
        return Response([
            {key: value.isoformat() if hasattr(value, "isoformat") else str(value) if isinstance(value, Decimal) else value
             for key, value in row.items()}
            for row in rows
        ])


class PartyBalancesAPIView(APIView):
    """Read-only customer receivables and supplier payables from posted ledgers."""
    permission_classes = [RMSRolePermission]

    def get(self, request):
        party_type = request.query_params.get("type", "customers")
        if party_type == "customers":
            view_name = "v_customer_receivable_balances"
            id_column = "customer_id"
        elif party_type == "suppliers":
            view_name = "v_supplier_payable_balances"
            id_column = "supplier_id"
        else:
            return _error("نوع كشف الرصيد غير صحيح.")
        party_id = request.query_params.get("party_id")
        sql = f"SELECT * FROM {view_name}"
        params = []
        if party_id:
            sql += f" WHERE {id_column} = %s"
            params.append(party_id)
        sql += " ORDER BY 3"
        with connection.cursor() as cursor:
            cursor.execute(sql, params)
            columns = [column[0] for column in cursor.description]
            rows = [dict(zip(columns, row)) for row in cursor.fetchall()]
        return Response([
            {key: str(value) if isinstance(value, Decimal) else value for key, value in row.items()}
            for row in rows
        ])
