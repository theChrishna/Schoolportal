from django.urls import path
from django.views.generic import RedirectView

from . import views

app_name = "core"

urlpatterns = [
    path("select-institute/", views.SelectInstituteView.as_view(), name="select_institute"),
    path("setup/", views.DataToolsView.as_view(), name="data_tools"),  # "Setup" (was "Data tools")
    # The old address forwards, so bookmarks and printed instructions keep working.
    path("data-tools/", RedirectView.as_view(pattern_name="core:data_tools", permanent=True, query_string=True)),
    path("access/", views.AccessListView.as_view(), name="access_list"),
    path("access/grant/", views.GrantAccessView.as_view(), name="access_grant"),
    path("access/<int:pk>/remove/", views.RemoveAccessView.as_view(), name="access_remove"),
]
