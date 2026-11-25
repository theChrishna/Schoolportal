from django.contrib.auth import views as auth_views
from django.urls import path

from .forms import EmailAuthenticationForm
from .language import set_language
from .appearance import set_theme
from .menu import set_menu
from .profile_views import MyAccountView
from .password import ChangeMyPasswordView

app_name = "accounts"

urlpatterns = [
    path(
        "login/",
        auth_views.LoginView.as_view(
            authentication_form=EmailAuthenticationForm,
            redirect_authenticated_user=True,
        ),
        name="login",
    ),
    # Django 5 only allows logout by POST (protects against CSRF logout links).
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("language/", set_language, name="language"),
    path("menu/", set_menu, name="menu"),
    path("appearance/", set_theme, name="appearance"),
    path("me/", MyAccountView.as_view(), name="me"),
    path("password/", ChangeMyPasswordView.as_view(), name="change_password"),
]
