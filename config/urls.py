from django.contrib import admin
from django.urls import include, path

from apps.core.views import HomeView

urlpatterns = [
    path("", HomeView.as_view(), name="home"),
    path("accounts/", include("apps.accounts.urls")),
    path("students/", include("apps.students.urls")),
    path("", include("apps.documents.urls")),
    path("", include("apps.core.urls")),
    path("admin/", admin.site.urls),
]
