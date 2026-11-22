from django.urls import path

from . import views

app_name = "scholarships"

urlpatterns = [
    path("", views.ScholarshipListView.as_view(), name="list"),
    path("new/", views.ApplicationCreateView.as_view(), name="create"),
    path("schemes/", views.SchemeListView.as_view(), name="schemes"),
    path("schemes/new/", views.SchemeEditView.as_view(), name="scheme_create"),
    path("schemes/<int:pk>/edit/", views.SchemeEditView.as_view(), name="scheme_edit"),
    path("<int:pk>/", views.ApplicationDetailView.as_view(), name="detail"),
    path("<int:pk>/status/<str:to_status>/", views.StatusChangeView.as_view(), name="status"),
    path("<int:pk>/correct/", views.CorrectStatusView.as_view(), name="correct"),
    path("<int:pk>/payment/", views.PaymentView.as_view(), name="payment"),
    path("<int:pk>/payment/<int:payment_pk>/correct/", views.ReversePaymentView.as_view(), name="payment_reverse"),
    path("<int:pk>/undertaking/", views.UndertakingView.as_view(), name="undertaking"),
]
