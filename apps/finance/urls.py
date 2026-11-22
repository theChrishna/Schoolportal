from django.urls import path

from . import views

app_name = "finance"

urlpatterns = [
    path("collect/", views.CollectSearchView.as_view(), name="collect_search"),
    path("collect/<int:pk>/", views.CollectView.as_view(), name="collect"),
    path("receipts/<int:pk>/", views.ReceiptView.as_view(), name="receipt"),
    path("receipts/<int:pk>/print/", views.ReceiptPrintView.as_view(), name="receipt_print"),
    path("collections/", views.CollectionsView.as_view(), name="collections"),
    path("setup/receipt-details/", views.ReceiptDetailsView.as_view(), name="receipt_details"),
    path("setup/accounts/", views.MoneyAccountsView.as_view(), name="accounts"),
    path("setup/accounts/new/", views.BankAccountEditView.as_view(), name="bank_create"),
    path("setup/accounts/<int:pk>/edit/", views.BankAccountEditView.as_view(), name="bank_edit"),
]
