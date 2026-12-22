from django.urls import path

from . import views, views_accounting, views_payables

app_name = "med_finance"
urlpatterns = [
    path("", views.desk_view, name="desk"),
    path("", views.desk_view, name="home"),
    # The same desk as the menu entry of the front desk ("Balcão"), who does not pay bills (#460).
    path("counter/", views.desk_view, name="counter"),
    path("setup/", views.setup_view, name="setup"),
    path("setup/prices/", views.setup_prices_view, name="setup_prices"),
    path("sessions/open/", views.session_open, name="session_open"),
    path("sessions/<uuid:session_id>/", views.session_view, name="session"),
    path("sessions/<uuid:session_id>/movement/", views.session_movement, name="session_movement"),
    path("sessions/<uuid:session_id>/close/", views.session_close, name="session_close"),
    path("charges/", views.charges_view, name="charges"),
    path("charges/new/", views.charge_new, name="charge_new"),
    path("charges/<uuid:charge_id>/", views.charge_view, name="charge"),
    path("charges/<uuid:charge_id>/<slug:action>/", views.charge_action, name="charge_action"),
    path("payments/<uuid:payment_id>/reverse/", views.payment_reverse, name="payment_reverse"),
    path("appointments/<uuid:appointment_id>/collect/", views.collect, name="collect"),
    path("receipts/", views.receipts_view, name="receipts"),
    path("receipts/<uuid:receipt_id>/", views.receipt_view, name="receipt"),
    path("receipts/<uuid:receipt_id>/print/", views.receipt_print, name="receipt_print"),
    path("receipts/<uuid:receipt_id>/void/", views.receipt_void, name="receipt_void"),
    path("reports/daily/", views.daily_view, name="daily"),
    path("reports/receipts/", views.receipts_report_view, name="receipts_report"),
    path("reports/receipts/csv/", views.receipts_report_csv, name="receipts_report_csv"),
    path("reports/receivables/", views.receivables_view, name="receivables"),
    # Accounting consultation (#246): read-only entries and ledger statements on the clinic's default book.
    path("accounting/", views_accounting.entries_view, name="accounting_entries"),
    path("accounting/entries/<uuid:entry_id>/", views_accounting.entry_view, name="accounting_entry"),
    path("accounting/trial-balance/", views_accounting.trial_balance_view, name="accounting_trial_balance"),
    path("accounting/income-statement/", views_accounting.income_statement_view, name="accounting_income_statement"),
    path("accounting/cash-flow/", views_accounting.cash_flow_view, name="accounting_cash_flow"),
    path("accounting/statement/", views_accounting.account_statement_view, name="accounting_statement"),
    path("patients/<uuid:patient_id>/", views.patient_section, name="patient_section"),
    # Accounts payable (#230-#234): a container of its own, read by the Financeiro only by default.
    path("payables/setup/", views_payables.payables_setup, name="payables_setup"),
    path("bills/", views_payables.bills_view, name="bills"),
    path("bills/new/", views_payables.bill_new, name="bill_new"),
    path("bills/generate/", views_payables.bills_generate, name="bills_generate"),
    path("bills/<uuid:bill_id>/", views_payables.bill_view, name="bill"),
    path(
        "bills/<uuid:bill_id>/files/<uuid:attachment_id>/",
        views_payables.bill_attachment,
        name="bill_attachment",
    ),
    path(
        "bills/<uuid:bill_id>/payments/<uuid:payment_id>/reverse/",
        views_payables.bill_payment_reverse,
        name="bill_payment_reverse",
    ),
    path("bills/<uuid:bill_id>/<slug:action>/", views_payables.bill_action, name="bill_action"),
    path("suppliers/", views_payables.suppliers_view, name="suppliers"),
    path("suppliers/<uuid:supplier_id>/", views_payables.supplier_view, name="supplier"),
    path("recurrences/", views_payables.recurrences_view, name="recurrences"),
    path("recurrences/<uuid:recurrence_id>/", views_payables.recurrence_view, name="recurrence"),
    path("reports/payables/", views_payables.payables_report_view, name="payables_report"),
    path("reports/bill-payments/", views_payables.bill_payments_report_view, name="bill_payments_report"),
    path(
        "reports/bill-payments/csv/",
        views_payables.bill_payments_report_csv,
        name="bill_payments_report_csv",
    ),
    # Configurações › Financeiro (#239, docs/interface.md): the screen of the manifest (the core guards it
    # with apps.manage) leads to the first tab; each tab keeps its own authorization and the app's activation.
    path("settings/", views.settings_view, name="settings"),
    path("settings/desks/", views.settings_desks, name="settings_desks"),
    path("settings/desks/<uuid:desk_id>/", views.settings_desk, name="settings_desk"),
    path("settings/prices/", views.settings_prices, name="settings_prices"),
    path("settings/prices/new/", views.settings_price_new, name="settings_price_new"),
    path("settings/prices/adjust/", views.settings_prices_adjust, name="settings_prices_adjust"),
    path("settings/prices/<uuid:item_id>/", views.settings_price, name="settings_price"),
    path("settings/prices/<uuid:item_id>/change/", views.settings_price_change, name="settings_price_change"),
    path(
        "settings/prices/<uuid:item_id>/deactivate/",
        views.settings_price_deactivate,
        name="settings_price_deactivate",
    ),
    path(
        "settings/prices/<uuid:item_id>/reactivate/",
        views.settings_price_reactivate,
        name="settings_price_reactivate",
    ),
]
