from django.urls import path

from . import api

app_name = "med_finance_api"
urlpatterns = [
    path("price-items/", api.PriceItemsAPI.as_view(), name="price_items"),
    path("charges/", api.ChargesAPI.as_view(), name="charges"),
    path("charges/<uuid:charge_id>/", api.ChargeAPI.as_view(), name="charge"),
    path("charges/<uuid:charge_id>/payments/", api.PaymentsAPI.as_view(), name="payments"),
    path("receipts/<uuid:receipt_id>/", api.ReceiptAPI.as_view(), name="receipt"),
    # Accounts payable (#235).
    path("bills/", api.BillsAPI.as_view(), name="bills"),
    path("bills/<uuid:bill_id>/", api.BillAPI.as_view(), name="bill"),
    path("bills/<uuid:bill_id>/payments/", api.BillPaymentsAPI.as_view(), name="bill_payments"),
    path("suppliers/", api.SuppliersAPI.as_view(), name="suppliers"),
]
