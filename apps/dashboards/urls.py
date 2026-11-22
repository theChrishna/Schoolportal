from django.urls import path

from . import views

app_name = "dashboards"

urlpatterns = [
    path("", views.DashboardHomeView.as_view(), name="home"),
    path("money/", views.MoneyView.as_view(), name="money"),
    path("students/", views.StudentsView.as_view(), name="students"),
    path("scholarships/", views.ScholarshipsView.as_view(), name="scholarships"),
    path("all-institutes/", views.CombinedView.as_view(), name="combined"),
]
