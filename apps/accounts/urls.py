from django.contrib.auth import views as auth_views
from django.urls import path

from .forms import EmailAuthenticationForm
from .language import set_language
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
    path("password/", ChangeMyPasswordView.as_view(), name="change_password"),
]
