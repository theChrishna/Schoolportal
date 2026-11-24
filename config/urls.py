from django.conf import settings
from django.contrib import admin
from django.urls import include, path

from apps.core.views import HomeView

urlpatterns = [
    path("", HomeView.as_view(), name="home"),
    path("accounts/", include("apps.accounts.urls")),
    path("students/", include("apps.students.urls")),
    path("academics/", include("apps.academics.urls")),
    path("fees/", include("apps.fees.urls")),
    path("money/", include("apps.finance.urls")),
    path("dashboard/", include("apps.dashboards.urls")),
    path("staff/", include("apps.staff.urls")),
    path("exams/", include("apps.exams.urls")),
    path("scholarships/", include("apps.scholarships.urls")),
    path("", include("apps.documents.urls")),
    path("", include("apps.core.urls")),
    path("admin/", admin.site.urls),
]

# Development only: never registered in production (DEBUG off). The view checks DEBUG again.
if settings.DEBUG:
    from apps.core.views_dev import TypeSampleView

    urlpatterns += [path("dev/type-sample/", TypeSampleView.as_view(), name="dev_type_sample")]
