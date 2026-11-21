from django.urls import path

from . import views

app_name = "documents"

doc = "students/<int:student_pk>/documents/<int:doc_pk>"

urlpatterns = [
    path("students/<int:student_pk>/documents/upload/", views.UploadView.as_view(), name="upload"),
    path(f"{doc}/", views.HistoryView.as_view(), name="history"),
    path(f"{doc}/open/", views.OpenView.as_view(), name="open"),
    path(f"{doc}/replace/", views.ReplaceView.as_view(), name="replace"),
    path(f"{doc}/verify/", views.VerifyView.as_view(), name="verify"),
    path(f"{doc}/reject/", views.RejectView.as_view(), name="reject"),
    path("documents/missing/", views.MissingDocumentsView.as_view(), name="missing"),
    path("documents/bulk/", views.BulkStartView.as_view(), name="bulk"),
    path("documents/bulk/<int:pk>/", views.BulkPreviewView.as_view(), name="bulk_preview"),
    path("documents/bulk/<int:pk>/confirm/", views.BulkConfirmView.as_view(), name="bulk_confirm"),
    path("documents/bulk/<int:pk>/cancel/", views.BulkCancelView.as_view(), name="bulk_cancel"),
    path("documents/types/", views.TypeListView.as_view(), name="types"),
    path("documents/types/new/", views.TypeEditView.as_view(), name="type_create"),
    path("documents/types/standard/", views.TypeStandardView.as_view(), name="type_standard"),
    path("documents/types/<int:pk>/edit/", views.TypeEditView.as_view(), name="type_edit"),
]
