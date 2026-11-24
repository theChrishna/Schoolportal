from django.contrib.auth.mixins import LoginRequiredMixin
from django.views.generic import TemplateView


class MyAccountView(LoginRequiredMixin, TemplateView):
    """
    "My account": the profile menu's items as a page. It is what the profile button links to without scripts, and
    it lists the same items, from the same list (apps/accounts/profile.py).
    """

    template_name = "accounts/my_account.html"
