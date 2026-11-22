from django.urls import path

from . import views

app_name = "exams"

urlpatterns = [
    path("", views.ExamListView.as_view(), name="list"),
    path("new/", views.ExamEditView.as_view(), name="create"),
    path("<int:pk>/", views.ExamDetailView.as_view(), name="detail"),
    path("<int:pk>/edit/", views.ExamEditView.as_view(), name="edit"),
]
