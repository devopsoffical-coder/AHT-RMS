from rest_framework.permissions import BasePermission


class RMSRolePermission(BasePermission):
    """Enforce Django group permissions for the main RMS modules."""

    def has_permission(self, request, view):
        user = request.user
        if not user or not user.is_authenticated:
            return False
        if user.is_superuser:
            return True

        path = request.path_info
        # HR APIs enforce their own granular model permissions inside each
        # view via _hr_access. Let those checks run instead of rejecting the
        # request here before the HR-specific permission policy is evaluated.
        if path.startswith("/api/hr/"):
            return True

        method = request.method.upper()
        required = None

        if path == "/api/reports/returns/detailed/" and request.query_params.get("mode") == "invoice-exchange":
            # This report contains both sales and purchase financial documents.
            # A returns-only role must not gain access through the shared reports URL.
            return user.has_perm("core.view_salesinvoice") and user.has_perm("core.view_purchaseinvoice")
        elif path.startswith("/api/dashboard/") or path.startswith("/api/reports/"):
            required = "core.view_returnheader"
        elif path.startswith("/api/returns/"):
            if path.rstrip("/") == "/api/returns" and method == "POST":
                required = "core.add_returnheader"
            else:
                required = "core.view_returnheader" if method == "GET" else "core.change_returnheader"
        elif path.startswith("/api/invoice-exchanges/"):
            if path.rstrip("/").endswith("/reverse"):
                try:
                    exchange_id = int(path.rstrip("/").split("/")[-2])
                    from django.db import connection
                    with connection.cursor() as cursor:
                        cursor.execute(
                            "SELECT invoice_type FROM invoice_exchange_settlements WHERE id=%s",
                            [exchange_id],
                        )
                        row = cursor.fetchone()
                    invoice_type = row[0] if row else ""
                except (TypeError, ValueError, IndexError):
                    return False
            else:
                invoice_type = request.query_params.get("invoice_type", "") if method == "GET" else request.data.get("invoice_type", "")
            model = {"sales": "salesinvoice", "purchase": "purchaseinvoice"}.get(invoice_type)
            if not model:
                return False
            action = "view" if method == "GET" else "change"
            required = f"core.{action}_{model}"
        elif path.startswith("/api/invoices/") or path.startswith("/api/invoice-management/"):
            if path.startswith("/api/invoice-management/") and path.rstrip("/") != "/api/invoice-management":
                segments = path.rstrip("/").split("/")
                if segments[-1] in ("post", "cancel", "correction-post") and len(segments) >= 5:
                    invoice_type = segments[-3]
                elif segments[-1] == "correction-preview" and len(segments) >= 6:
                    invoice_type = segments[-3]
                elif len(segments) >= 4 and segments[-1].isdigit():
                    invoice_type = segments[-2]
                else:
                    invoice_type = ""
            else:
                invoice_type = request.query_params.get("type", "sales") if method == "GET" else request.data.get("invoice_type", "")
            model = {"sales": "salesinvoice", "purchase": "purchaseinvoice"}.get(invoice_type)
            if not model:
                return False
            action = "view" if method == "GET" or path.rstrip("/").endswith("/correction-preview") else "add" if path.rstrip("/") == "/api/invoice-management" and method == "POST" else "change"
            required = f"core.{action}_{model}"
        elif path.startswith("/api/consumption-policies/"):
            if method == "GET":
                required = "core.view_itemconsumptionrule"
            else:
                return user.has_perm("core.add_itemconsumptionrule") or user.has_perm("core.change_itemconsumptionrule")
        elif path.startswith("/api/stock/"):
            required = "core.view_stockmovement"
        elif path.startswith("/api/master-data/"):
            kind = path.split("/")[3] if len(path.split("/")) > 3 else ""
            model = {"branches": "branch", "warehouses": "warehouse", "customers": "customer",
                     "suppliers": "supplier", "items": "item", "units": "unit",
                     "categories": "itemcategory"}.get(kind)
            if model:
                action = "view" if method == "GET" else "add" if method == "POST" else "change"
                required = f"core.{action}_{model}"
        elif path.startswith("/api/lookups/"):
            kind = request.query_params.get("kind", "")
            model = {"branches": "branch", "warehouses": "warehouse", "customers": "customer",
                     "suppliers": "supplier", "items": "item", "units": "unit",
                     "categories": "itemcategory"}.get(kind)
            if kind == "customer-return-stock":
                required = "core.view_returnline"
            elif model:
                required = f"core.view_{model}"
        elif path.startswith("/api/customers/") and path.endswith("/credit/"):
            required = "core.view_customerbalancetransaction" if method == "GET" else "core.change_customerbalancetransaction"
        elif path.startswith("/api/suppliers/") and path.endswith("/credit/"):
            required = "core.view_supplierbalancetransaction" if method == "GET" else "core.change_supplierbalancetransaction"
        elif path.startswith("/api/party-ledger/") or path.startswith("/api/party-balances/"):
            party_type = request.query_params.get("type", "customers")
            model = {"customers": "customerbalancetransaction", "suppliers": "supplierbalancetransaction"}.get(party_type)
            if not model:
                return False
            required = f"core.view_{model}"
        elif path.startswith("/api/party-open-invoices/"):
            party_type = request.query_params.get("type", "customers")
            model = {"customers": "salesinvoice", "suppliers": "purchaseinvoice"}.get(party_type)
            if not model:
                return False
            required = f"core.view_{model}"
        elif path.startswith("/api/party-settlements/"):
            action = "view" if method == "GET" else "change"
            if path.rstrip("/").endswith("/reverse"):
                try:
                    settlement_id = int(path.rstrip("/").split("/")[-2])
                    from django.db import connection
                    with connection.cursor() as cursor:
                        cursor.execute("SELECT party_type FROM party_settlements WHERE id = %s", [settlement_id])
                        row = cursor.fetchone()
                    party_type = {"customer": "customers", "supplier": "suppliers"}.get(row[0]) if row else None
                except (TypeError, ValueError, IndexError):
                    return False
            elif method == "GET":
                party_type = request.query_params.get("type", "customers")
            else:
                party_type = request.data.get("party_type", "")
            model = {"customers": "customerbalancetransaction", "suppliers": "supplierbalancetransaction"}.get(party_type)
            if not model:
                return False
            required = f"core.{action}_{model}"
        elif path.startswith("/api/return-settlements/"):
            required = "core.view_returnheader" if method == "GET" else "core.change_returnheader"
        elif path.startswith("/api/financial-accounts/"):
            action = "view" if method == "GET" else "add" if method == "POST" else "change"
            required = f"core.{action}_financialaccount"

        if required is None:
            return False
        if user.has_perm(required):
            return True
        return False
