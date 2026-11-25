from django.urls import path
from django.views.generic import RedirectView

from . import onboarding_views, views

app_name = "core"

urlpatterns = [
    path("select-institute/", views.SelectInstituteView.as_view(), name="select_institute"),
    path("setup/", views.DataToolsView.as_view(), name="data_tools"),  # "Setup" (was "Data tools")
    path("setup/start/", onboarding_views.WelcomeView.as_view(), name="welcome"),  # first run: no group yet
    path("setup/checklist/", onboarding_views.ChecklistView.as_view(), name="checklist"),
    # The old address forwards, so bookmarks and printed instructions keep working.
    path("data-tools/", RedirectView.as_view(pattern_name="core:data_tools", permanent=True, query_string=True)),
    path("access/", views.AccessListView.as_view(), name="access_list"),
    path("access/grant/", views.GrantAccessView.as_view(), name="access_grant"),
    path("access/add-person/", onboarding_views.AddPersonView.as_view(), name="access_add_person"),
    path("access/<int:pk>/remove/", views.RemoveAccessView.as_view(), name="access_remove"),
]
