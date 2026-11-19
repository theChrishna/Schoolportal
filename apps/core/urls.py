from django.urls import path

from . import views

app_name = "core"

urlpatterns = [
    path("select-institute/", views.SelectInstituteView.as_view(), name="select_institute"),
    path("access/", views.AccessListView.as_view(), name="access_list"),
    path("access/grant/", views.GrantAccessView.as_view(), name="access_grant"),
    path("access/<int:pk>/remove/", views.RemoveAccessView.as_view(), name="access_remove"),
]
