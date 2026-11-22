from django.urls import path

from . import views

app_name = "exams"

urlpatterns = [
    path("", views.ExamListView.as_view(), name="list"),
    path("new/", views.ExamEditView.as_view(), name="create"),
    path("<int:pk>/", views.ExamDetailView.as_view(), name="detail"),
    path("<int:pk>/edit/", views.ExamEditView.as_view(), name="edit"),
    path("<int:pk>/attendance/", views.AttendanceEntryView.as_view(), name="attendance"),
    path("<int:pk>/more-absent/", views.MoreAbsentView.as_view(), name="more_absent"),
    path("<int:pk>/sheets/", views.SheetUploadView.as_view(), name="sheet_upload"),
    path("<int:pk>/sheets/<int:sheet_pk>/open/", views.SheetOpenView.as_view(), name="sheet_open"),
    path("<int:pk>/correct/", views.FindMarkView.as_view(), name="find_mark"),
    path("<int:pk>/marks/<int:mark_pk>/correct/", views.CorrectMarkView.as_view(), name="correct"),
    path("<int:pk>/blank-sheet/", views.BlankSheetView.as_view(), name="blank_sheet"),
]
