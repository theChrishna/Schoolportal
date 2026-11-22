from django.urls import path

from . import views, views_8b, views_8c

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
    path("cheques/", views_8b.ChequesView.as_view(), name="cheques"),
    path("cheques/<int:pk>/cleared/", views_8b.ChequeSettleView.as_view(), name="cheque_clear"),
    path("cheques/<int:pk>/bounced/", views_8b.ChequeSettleView.as_view(bounce=True), name="cheque_bounce"),
    path("receipts/<int:pk>/cancel/", views_8b.ReceiptCancelView.as_view(), name="receipt_cancel"),
    path("student/<int:pk>/use-extra/", views_8b.MoveExtraView.as_view(), name="move_extra"),
    path("student/<int:pk>/refund/", views_8b.RefundAskView.as_view(), name="refund_ask"),
    path("refunds/", views_8b.RefundListView.as_view(), name="refunds"),
    path("refunds/<int:pk>/decide/", views_8b.RefundDecideView.as_view(), name="refund_decide"),
    path("refunds/<int:pk>/pay/", views_8b.RefundPayView.as_view(), name="refund_pay"),
    path("refunds/<int:pk>/note/", views_8b.RefundNoteView.as_view(), name="refund_note"),
    path("hand-over/", views_8c.HandOverView.as_view(), name="hand_over"),
    path("cash-closes/", views_8c.CloseListView.as_view(), name="cash_closes"),
    path("cash-closes/<int:pk>/", views_8c.CloseSlipView.as_view(), name="cash_close"),
    path("cash-closes/<int:pk>/count/", views_8c.CountView.as_view(), name="cash_count"),
    path("deposit/", views_8c.DepositView.as_view(), name="deposit"),
    path("today/", views_8c.TodayView.as_view(), name="today"),
]
