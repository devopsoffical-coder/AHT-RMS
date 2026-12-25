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
        method = request.method.upper()
        required = None

        if path.startswith("/api/dashboard/") or path.startswith("/api/reports/"):
            required = "core.view_returnheader"
        elif path.startswith("/api/returns/"):
            if path.rstrip("/") == "/api/returns" and method == "POST":
                required = "core.add_returnheader"
            else:
                required = "core.view_returnheader" if method == "GET" else "core.change_returnheader"
        elif path.startswith("/api/invoices/") or path.startswith("/api/invoice-management/"):
            choices = ["core.view_salesinvoice", "core.view_purchaseinvoice"] if method == "GET" else ["core.add_salesinvoice", "core.add_purchaseinvoice", "core.change_salesinvoice", "core.change_purchaseinvoice"]
            return any(user.has_perm(code) for code in choices)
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
            return (
                user.has_perm("core.view_customerbalancetransaction")
                or user.has_perm("core.view_supplierbalancetransaction")
            )
        elif path.startswith("/api/party-open-invoices/"):
            return user.has_perm("core.view_salesinvoice") or user.has_perm("core.view_purchaseinvoice")
        elif path.startswith("/api/party-settlements/"):
            choices = (
                ["core.view_customerbalancetransaction", "core.view_supplierbalancetransaction"]
                if method == "GET"
                else ["core.change_customerbalancetransaction", "core.change_supplierbalancetransaction"]
            )
            return any(user.has_perm(code) for code in choices)
        elif path.startswith("/api/return-settlements/"):
            required = "core.view_returnheader" if method == "GET" else "core.change_returnheader"
        elif path.startswith("/api/financial-accounts/"):
            required = "core.view_financialaccount" if method == "GET" else "core.change_financialaccount"

        return True if required is None else user.has_perm(required)
