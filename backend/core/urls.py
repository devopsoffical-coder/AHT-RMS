from django.urls import path
from .views import health
from .api import (
    ConsumptionPolicyAPIView, CustomerCreditAPIView, SupplierCreditAPIView, DashboardAPIView, InvoiceLookupAPIView, LookupAPIView,
    ReturnActionAPIView, ReturnDetailAPIView, ReturnListCreateAPIView,\n    ReturnsReportAPIView, StockInquiryAPIView, StockMovementsAPIView,
)

urlpatterns = [
    path("health/", health, name="health"),
    path("dashboard/", DashboardAPIView.as_view(), name="dashboard"),\n    path("stock/", StockInquiryAPIView.as_view(), name="stock-inquiry"),\n    path("stock/movements/", StockMovementsAPIView.as_view(), name="stock-movements"),\n    path("reports/returns/", ReturnsReportAPIView.as_view(), name="returns-report"),
    path("lookups/", LookupAPIView.as_view(), name="lookups"),
    path("invoices/", InvoiceLookupAPIView.as_view(), name="invoice-lookup"),
    path("consumption-policies/", ConsumptionPolicyAPIView.as_view(), name="consumption-policies"),
    path("returns/", ReturnListCreateAPIView.as_view(), name="return-list-create"),
    path("returns/<int:return_id>/", ReturnDetailAPIView.as_view(), name="return-detail"),
    path("returns/<int:return_id>/<str:action>/", ReturnActionAPIView.as_view(), name="return-action"),
    path("customers/<int:customer_id>/credit/", CustomerCreditAPIView.as_view(), name="customer-credit"),
    path("suppliers/<int:supplier_id>/credit/", SupplierCreditAPIView.as_view(), name="supplier-credit"),
]
