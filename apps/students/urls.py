from django.urls import path

from . import views

app_name = "students"

urlpatterns = [
    path("", views.StudentListView.as_view(), name="list"),
    path("new/", views.StudentCreateView.as_view(), name="create"),
    path("new/fees/", views.AdmissionFeesView.as_view(), name="admission_fees"),
    path("<int:pk>/", views.StudentDetailView.as_view(), name="detail"),
    path("<int:pk>/print/", views.StudentPrintView.as_view(), name="print"),
    path("<int:pk>/edit/", views.StudentUpdateView.as_view(), name="edit"),
    path("<int:pk>/status/", views.StudentStatusView.as_view(), name="status"),
    path("<int:pk>/class/", views.StudentClassView.as_view(), name="class"),
    path("<int:pk>/guardians/add/", views.GuardianAddView.as_view(), name="guardian_add"),
    path("<int:pk>/guardians/<int:link_pk>/unlink/", views.GuardianUnlinkView.as_view(), name="guardian_unlink"),
    path("guardians/<int:pk>/edit/", views.GuardianUpdateView.as_view(), name="guardian_edit"),
    path("import/", views.ImportStartView.as_view(), name="import"),
    path("import/template.<str:fmt>", views.ImportTemplateView.as_view(), name="import_template"),
    path("import/<int:pk>/", views.ImportPreviewView.as_view(), name="import_preview"),
    path("import/<int:pk>/confirm/", views.ImportConfirmView.as_view(), name="import_confirm"),
    path("import/<int:pk>/cancel/", views.ImportCancelView.as_view(), name="import_cancel"),
    path("import/<int:pk>/checked.xlsx", views.ImportErrorReportView.as_view(), name="import_report"),
]
