from django.urls import path

from . import views

app_name = "med_finance"
urlpatterns = [
    path("", views.desk_view, name="desk"),
    path("", views.desk_view, name="home"),
    path("setup/", views.setup_view, name="setup"),
    # The card of Configurações → Apps (#182): the core guards this entry with apps.manage, the page it
    # leads to keeps its own authorization and the app's activation, so declaring the screen changes no page.
    path("desks/", views.desks_view, name="desks"),
    path("screens/desks/", views.desks_screen, name="screen_desks"),
    path("screens/prices/", views.prices_screen, name="screen_prices"),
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
    path("prices/", views.prices_view, name="prices"),
    path("prices/<uuid:item_id>/", views.price_view, name="price"),
    path("prices/<uuid:item_id>/deactivate/", views.price_deactivate, name="price_deactivate"),
    path("prices/<uuid:item_id>/reactivate/", views.price_reactivate, name="price_reactivate"),
    path("reports/daily/", views.daily_view, name="daily"),
    path("reports/receipts/", views.receipts_report_view, name="receipts_report"),
    path("reports/receipts/csv/", views.receipts_report_csv, name="receipts_report_csv"),
    path("reports/receivables/", views.receivables_view, name="receivables"),
    path("patients/<uuid:patient_id>/", views.patient_section, name="patient_section"),
]
