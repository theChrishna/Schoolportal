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
    path("<int:pk>/exam-by-hand/", views.ExamByHandView.as_view(), name="exam_by_hand"),
    path("exams/", views.ExamsToTrackView.as_view(), name="exams"),
    path("exams/<int:exam_pk>/follow-up/", views.TrackExamView.as_view(), name="track_exam"),
    path("absent/", views.AbsentListView.as_view(), name="absent"),
    path("upload/", views.ImportStartView.as_view(), name="import"),
    path("upload/template.<str:fmt>", views.ImportTemplateView.as_view(), name="import_template"),
    path("upload/<int:pk>/", views.ImportPreviewView.as_view(), name="import_preview"),
    path("upload/<int:pk>/confirm/", views.ImportConfirmView.as_view(), name="import_confirm"),
    path("upload/<int:pk>/cancel/", views.ImportCancelView.as_view(), name="import_cancel"),
    path("pay-back/", views.PayBackListView.as_view(), name="pay_back"),
    path("exam-results/<int:pk>/must-pay-back/", views.ConfirmDueView.as_view(), name="confirm_due"),
    path("exam-results/<int:pk>/correct/", views.CorrectConditionView.as_view(), name="correct_condition"),
    path("exam-results/<int:pk>/mark-absent/", views.MarkAbsentView.as_view(), name="mark_absent"),
    path("exam-results/<int:pk>/pay-back/", views.RepaymentView.as_view(), name="repayment"),
    path("exam-results/<int:pk>/proof/", views.ProofUploadView.as_view(), name="proof_upload"),
    path("exam-results/<int:pk>/pay-back/<int:repayment_pk>/correct/", views.ReverseRepaymentView.as_view(), name="repayment_reverse"),
]
