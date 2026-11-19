from django.contrib.auth.mixins import LoginRequiredMixin
from django.views.generic import TemplateView


class HomeView(LoginRequiredMixin, TemplateView):
    """Placeholder dashboard. Real dashboards come in step 11."""

    template_name = "home.html"
