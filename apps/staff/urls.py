from django.urls import path

from . import views, views_attendance

app_name = "staff"

urlpatterns = [
    path("", views.StaffListView.as_view(), name="list"),
    path("new/", views.StaffCreateView.as_view(), name="create"),
    path("<int:pk>/", views.StaffDetailView.as_view(), name="detail"),
    path("<int:pk>/edit/", views.StaffUpdateView.as_view(), name="edit"),
    path("<int:pk>/job/", views.JobChangeView.as_view(), name="job"),
    path("<int:pk>/left/", views.LeftView.as_view(), name="left"),
    path("<int:pk>/joined-again/", views.LeftView.as_view(rejoin=True), name="rejoin"),
    path("departments/", views.DepartmentsView.as_view(), name="departments"),
    path("holidays/", views.HolidaysView.as_view(), name="holidays"),
    path("holidays/<int:pk>/remove/", views.HolidayRemoveView.as_view(), name="holiday_remove"),
    path("holidays/copy/", views.HolidayCopyView.as_view(), name="holiday_copy"),
    path("working-days/", views.WorkingDaysView.as_view(), name="working_days"),
    path("import/", views.ImportStartView.as_view(), name="import"),
    path("import/template.<str:fmt>", views.ImportTemplateView.as_view(), name="import_template"),
    path("import/<int:pk>/", views.ImportPreviewView.as_view(), name="import_preview"),
    path("import/<int:pk>/confirm/", views.ImportConfirmView.as_view(), name="import_confirm"),
    path("import/<int:pk>/cancel/", views.ImportCancelView.as_view(), name="import_cancel"),
    path("import/<int:pk>/checked.xlsx", views.ImportReportView.as_view(), name="import_report"),
    path("attendance/", views_attendance.AttendanceDayView.as_view(), name="attendance"),
    path("attendance/month/", views_attendance.MonthSheetView.as_view(), name="attendance_month"),
]
