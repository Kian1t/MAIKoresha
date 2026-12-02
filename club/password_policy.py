from copy import copy

from django.contrib.auth.hashers import Argon2PasswordHasher
from django.contrib.auth.password_validation import UserAttributeSimilarityValidator
from django.core.exceptions import ValidationError
from django.views.debug import SafeExceptionReporterFilter


class ClubArgon2PasswordHasher(Argon2PasswordHasher):
    memory_cost = 64 * 1024  # KiB per simultaneous request.
    time_cost = 3
    parallelism = 1


class MaximumLengthValidator:
    def validate(self, password, user=None):
        if len(password) > 256:
            raise ValidationError(self.get_help_text(), code="password_too_long")

    def get_help_text(self):
        return "Пароль может содержать до 256 символов."


class MemberSimilarityValidator(UserAttributeSimilarityValidator):
    def validate(self, password, user=None):
        super().validate(password, user)
        if user is None or not user.pk:
            return
        from .models import Profile, VerifiedEmail

        recorded = copy(user)
        # Older profiles may store names only on the club profile.
        recorded.first_name = Profile.objects.filter(member__user_id=user.pk).values_list("name", flat=True).first()
        addresses = set(VerifiedEmail.objects.filter(member__user_id=user.pk).values_list("address", flat=True))
        addresses.add(getattr(user, "proposed_personal_email", None))
        for address in addresses:
            recorded.email = address
            super().validate(password, recorded)


class CredentialExceptionFilter(SafeExceptionReporterFilter):
    # A hashing backend or form validator can hold credentials in arbitrary
    # frame locals. Keep the stack and exception type for diagnosis.
    def get_traceback_frame_variables(self, request, tb_frame):
        if getattr(request, "sensitive_post_parameters", None):
            return [(name, self.cleansed_substitute) for name in tb_frame.f_locals]
        return super().get_traceback_frame_variables(request, tb_frame)

    def get_post_parameters(self, request):
        if getattr(request, "sensitive_post_parameters", None):
            return {key: self.cleansed_substitute for key in request.POST}
        return super().get_post_parameters(request)
