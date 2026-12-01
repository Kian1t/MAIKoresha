from django.contrib.admin import AdminSite
from django.contrib.admin.forms import AdminAuthenticationForm


def suspended_member(user):
    membership = getattr(user, "membership", None)
    return membership is not None and not membership.is_active


class ClubAdminAuthenticationForm(AdminAuthenticationForm):
    def confirm_login_allowed(self, user):
        super().confirm_login_allowed(user)
        if suspended_member(user):
            raise self.get_invalid_login_error()


class ClubAdminSite(AdminSite):
    login_form = ClubAdminAuthenticationForm

    def has_permission(self, request):
        return super().has_permission(request) and not suspended_member(request.user)
