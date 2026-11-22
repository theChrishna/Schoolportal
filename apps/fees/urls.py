from django.urls import path

from . import views

app_name = "fees"

urlpatterns = [
    path("setup/", views.SetupView.as_view(), name="setup"),
    path("setup/kinds/new/", views.HeadEditView.as_view(), name="head_create"),
    path("setup/kinds/<int:pk>/edit/", views.HeadEditView.as_view(), name="head_edit"),
    path("setup/plans/new/", views.PlanCreateView.as_view(), name="plan_create"),
    path("setup/plans/<int:pk>/", views.PlanEditView.as_view(), name="plan"),
    path("setup/<int:year>/class/<int:school_class>/", views.RatesView.as_view(), name="rates"),
    path("setup/<int:year>/class/<int:school_class>/takes/<int:head>/", views.OptionalView.as_view(), name="optional"),
    path("setup/fees/<int:pk>/correct/", views.CorrectView.as_view(), name="correct"),
    path("setup/copy/", views.CopyView.as_view(), name="copy"),
    path("setup/charges/", views.ChargeView.as_view(), name="charge"),
]
