from django.urls import path
from .detailed_reports import DetailedReturnsReportAPIView
from .views import health
from .hr_views import HRAttendanceAPIView, HREmployeesAPIView, HREmployeeDetailAPIView, HRLookupsAPIView
from .hr_operations_views import (HRAdvancesAPIView, HRAdvanceActionAPIView, HRPenaltiesAPIView, HRPenaltyActionAPIView, HRLeavesAPIView, HRLeaveActionAPIView, HRPayrollPeriodsAPIView, HRPayrollPeriodActionAPIView)
from .hr_payroll_entry_views import HRPayrollEntryAPIView
from .ai_assistant import ai_chat
from .maintenance_views import maintenance_backups, maintenance_download, maintenance_job, maintenance_start
from .auth_views import csrf_cookie, current_user, login_view, logout_view, setup_status, initial_setup
from .auth_management_views import user_collection, user_detail, role_collection
from .network_settings_views import network_configuration
from .api import (
    ConsumptionPolicyAPIView, CustomerCreditAPIView, SupplierCreditAPIView, DashboardAPIView, InvoiceLookupAPIView, LookupAPIView,
    ReturnActionAPIView, ReturnDetailAPIView, ReturnListCreateAPIView, MasterDataAPIView, InvoiceManagementAPIView, InvoiceDraftActionAPIView, InvoicePostingAPIView,
    InvoiceCorrectionPreviewAPIView, InvoiceCorrectionPostingAPIView, ReturnsReportAPIView, StockInquiryAPIView, StockMovementsAPIView, PartyBalancesAPIView, PartyLedgerStatementAPIView, PartyOpenInvoicesAPIView, PartySettlementsAPIView, PartySettlementReverseAPIView, FinancialAccountsAPIView, ReturnSettlementAPIView, InvoiceExchangeAPIView,
)

urlpatterns = [
    path("health/", health, name="health"),
    path("hr/employees/", HREmployeesAPIView.as_view(), name="hr-employees"),
    path("hr/attendance/", HRAttendanceAPIView.as_view(), name="hr-attendance"),
    path("hr/advances/", HRAdvancesAPIView.as_view(), name="hr-advances"),
    path("hr/advances/<int:advance_id>/action/", HRAdvanceActionAPIView.as_view(), name="hr-advance-action"),
    path("hr/penalties/", HRPenaltiesAPIView.as_view(), name="hr-penalties"),
    path("hr/penalties/<int:penalty_id>/action/", HRPenaltyActionAPIView.as_view(), name="hr-penalty-action"),
    path("hr/leaves/", HRLeavesAPIView.as_view(), name="hr-leaves"),
    path("hr/leaves/<int:leave_id>/action/", HRLeaveActionAPIView.as_view(), name="hr-leave-action"),
    path("hr/payroll/periods/", HRPayrollPeriodsAPIView.as_view(), name="hr-payroll-periods"),
    path("hr/payroll/periods/<int:period_id>/", HRPayrollPeriodActionAPIView.as_view(), name="hr-payroll-period-detail"),
    path("hr/payroll/entries/<int:entry_id>/", HRPayrollEntryAPIView.as_view(), name="hr-payroll-entry-detail"),
    path("hr/employees/<int:employee_id>/", HREmployeeDetailAPIView.as_view(), name="hr-employee-detail"),
    path("hr/lookups/<str:kind>/", HRLookupsAPIView.as_view(), name="hr-lookups"),
    path("ai/chat/", ai_chat, name="ai-chat"),
    path("maintenance/backups/", maintenance_backups, name="maintenance-backups"),
    path("maintenance/backups/<str:backup_id>/download/", maintenance_download, name="maintenance-download"),
    path("maintenance/jobs/<str:job_id>/", maintenance_job, name="maintenance-job"),
    path("maintenance/start/", maintenance_start, name="maintenance-start"),
    path("auth/csrf/", csrf_cookie, name="auth-csrf"),
    path("auth/setup-status/", setup_status, name="auth-setup-status"),
    path("auth/initial-setup/", initial_setup, name="auth-initial-setup"),
    path("auth/me/", current_user, name="auth-me"),
    path("auth/login/", login_view, name="auth-login"),
    path("auth/logout/", logout_view, name="auth-logout"),
    path("auth/users/", user_collection, name="auth-users"),
    path("auth/users/<int:user_id>/", user_detail, name="auth-user-detail"),
    path("auth/roles/", role_collection, name="auth-roles"),
    path("system/network-settings/", network_configuration, name="network-configuration"),
    path("dashboard/", DashboardAPIView.as_view(), name="dashboard"),
    path("stock/", StockInquiryAPIView.as_view(), name="stock-inquiry"),
    path("stock/movements/", StockMovementsAPIView.as_view(), name="stock-movements"),
    path("reports/returns/detailed/", DetailedReturnsReportAPIView.as_view(), name="detailed-returns-report"),
    path("reports/returns/", ReturnsReportAPIView.as_view(), name="returns-report"),
    path("lookups/", LookupAPIView.as_view(), name="lookups"),
    path("master-data/<str:kind>/", MasterDataAPIView.as_view(), name="master-data-list-create"),
    path("master-data/<str:kind>/<int:object_id>/", MasterDataAPIView.as_view(), name="master-data-detail"),
    path("invoices/", InvoiceLookupAPIView.as_view(), name="invoice-lookup"),    path("invoice-management/", InvoiceManagementAPIView.as_view(), name="invoice-management"),
    path("invoice-management/<str:invoice_type>/<int:invoice_id>/", InvoiceManagementAPIView.as_view(), name="invoice-management-detail"),
    path("invoice-management/<str:invoice_type>/<int:invoice_id>/correction-preview/", InvoiceCorrectionPreviewAPIView.as_view(), name="invoice-correction-preview"),
    path("invoice-management/<str:invoice_type>/<int:invoice_id>/correction-post/", InvoiceCorrectionPostingAPIView.as_view(), name="invoice-correction-post"),
    path("invoice-management/<str:invoice_type>/<int:invoice_id>/cancel/", InvoiceDraftActionAPIView.as_view(), name="invoice-draft-cancel"),
    path("invoice-management/<str:invoice_type>/<int:invoice_id>/post/", InvoicePostingAPIView.as_view(), name="invoice-post"),
    path("invoice-exchanges/", InvoiceExchangeAPIView.as_view(), name="invoice-exchanges"),
    path("invoice-exchanges/<int:exchange_id>/reverse/", InvoiceExchangeAPIView.as_view(), name="invoice-exchange-reverse"),
    path("consumption-policies/", ConsumptionPolicyAPIView.as_view(), name="consumption-policies"),
    path("returns/", ReturnListCreateAPIView.as_view(), name="return-list-create"),
    path("returns/<int:return_id>/", ReturnDetailAPIView.as_view(), name="return-detail"),
    path("returns/<int:return_id>/<str:action>/", ReturnActionAPIView.as_view(), name="return-action"),
    path("customers/<int:customer_id>/credit/", CustomerCreditAPIView.as_view(), name="customer-credit"),
    path("suppliers/<int:supplier_id>/credit/", SupplierCreditAPIView.as_view(), name="supplier-credit"),
    path("party-balances/", PartyBalancesAPIView.as_view(), name="party-balances"),
    path("return-settlements/", ReturnSettlementAPIView.as_view(), name="return-settlements"),
    path("party-open-invoices/", PartyOpenInvoicesAPIView.as_view(), name="party-open-invoices"),
    path("financial-accounts/", FinancialAccountsAPIView.as_view(), name="financial-accounts"),
    path("financial-accounts/<int:account_id>/", FinancialAccountsAPIView.as_view(), name="financial-account-detail"),
    path("party-settlements/", PartySettlementsAPIView.as_view(), name="party-settlements"),
    path("party-settlements/<int:settlement_id>/reverse/", PartySettlementReverseAPIView.as_view(), name="party-settlement-reverse"),
    path("party-ledger/", PartyLedgerStatementAPIView.as_view(), name="party-ledger"),
]
