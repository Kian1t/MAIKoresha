from django.contrib import admin
from django.contrib.auth.views import LogoutView
from django.urls import include, path

from club import accounts, connections
from club.models import LinkedAccount

urlpatterns = [
    path("admin/", admin.site.urls),
    path("login/", accounts.entrance, name="login"),
    path("login/code/", accounts.login_code, name="login_code"),
    path("account/", accounts.account_settings, name="account"),
    path("account/settings/", accounts.account_settings, name="account_settings"),
    path("account/project-alerts/", accounts.project_alerts, name="project_alerts"),
    path("account/email/", accounts.backup_start, name="backup_start"),
    path("account/email/code/", accounts.backup_code, name="backup_code"),
    path("logout/", LogoutView.as_view(next_page="login"), name="logout"),
    path("projects/", include("projects.urls")),
    path("", include("club.urls")),
]

for provider in LinkedAccount.Provider.values:
    for action in (connections.connect, connections.callback, connections.disconnect, connections.visibility):
        urlpatterns.append(path(f"account/{provider}/{action.__name__}/", action,
                                {"provider": provider}, name=f"{provider}_{action.__name__}"))
