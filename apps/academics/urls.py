from django.urls import path

from . import views

app_name = "academics"

urlpatterns = [
    path("years/", views.YearListView.as_view(), name="years"),
    path("years/new/", views.YearEditView.as_view(), name="year_create"),
    path("years/<int:pk>/edit/", views.YearEditView.as_view(), name="year_edit"),
    path("years/<int:pk>/make-current/", views.YearSetCurrentView.as_view(), name="year_current"),
    path("years/<int:pk>/close/", views.YearCloseView.as_view(), name="year_close"),
    path("classes/", views.ClassListView.as_view(), name="classes"),
    path("classes/new/", views.ClassEditView.as_view(), name="class_create"),
    path("classes/<int:pk>/edit/", views.ClassEditView.as_view(), name="class_edit"),
    path("check-class-names/", views.ConvertView.as_view(), name="convert"),
    path("next-year/", views.PromoteView.as_view(), name="promote"),
]
