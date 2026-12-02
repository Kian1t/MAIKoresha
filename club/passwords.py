from datetime import timedelta

from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate
from django.contrib.auth.forms import SetPasswordForm
from django.contrib.auth.hashers import make_password
from django.db import connection, transaction
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods

from .accounts import CodeForm, EmailForm, begin, client_source, start_login_code
from .email_codes import CodeError, consume, fingerprint, institution_email
from .models import EmailCode, PasswordLoginAttempt, VerifiedEmail
from .signin import enter_account, pending_member, registration_page


class LoginForm(EmailForm):
    password = forms.CharField(label="Пароль", required=False, strip=False,
                               widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}))


@transaction.atomic
def reserve_attempt(address, source):
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(1280198985, 2)")
    attempts = PasswordLoginAttempt.objects
    address_key = fingerprint("club.password.address", address)
    source_key = fingerprint("club.password.source", source)
    attempts.filter(created__lt=timezone.now() - timedelta(minutes=10)).delete()
    if attempts.filter(address_key=address_key).count() >= 8 or attempts.filter(source=source_key).count() >= 60:
        return None
    return attempts.create(address_key=address_key, source=source_key)


@never_cache
@sensitive_post_parameters("password")
@require_http_methods(["GET", "POST"])
def sign_in(request):
    if request.user.is_authenticated:
        return redirect("home")
    if request.method == "GET" and request.GET.get("next"):
        member = pending_member(request)
        if member:
            return registration_page(member, personal_code=request.session.get("register_code"))
    form = LoginForm(request.POST if request.method == "POST" else None)
    form.fields["email"].widget.attrs["autocomplete"] = "username"
    personal = False
    if request.method == "POST" and form.is_valid():
        address = form.cleaned_data["email"]
        personal = not institution_email(address)
        if not personal or request.POST.get("use_code") == "1":
            try:
                return start_login_code(request, address, "login")
            except CodeError as exc:
                form.add_error(None, str(exc))
        elif not form.cleaned_data["password"]:
            form.add_error("password", "Введите пароль для личной почты.")
        else:
            member = check_credentials(request, address, form)
            if member:
                return enter_account(request, member)
    return render(request, "sign_in.html", {"form": form, "domain": settings.MAI_EMAIL_DOMAIN, "personal": personal})


def check_credentials(request, address, form):
    attempt = reserve_attempt(address, client_source(request))
    if not attempt:
        form.add_error(None, "Слишком много попыток входа. Попробуйте через 10 минут.")
        return None
    identities = VerifiedEmail.objects.filter(address=address, kind="personal", member__is_active=True)
    username = identities.values_list("member__user__username", flat=True).first()
    password = form.cleaned_data["password"]
    if username is not None:
        user = authenticate(request, username=username, password=password)
        if user and identities.filter(member__user=user).exists():
            attempt.delete()
            return user.membership
    else:
        make_password(password)  # Same hashing work for an unknown address.
    form.add_error(None, "Неверная личная почта или пароль.")
    return None


@never_cache
@require_http_methods(["GET", "POST"])
def reset_start(request):
    form = EmailForm(request.POST if request.method == "POST" else None)
    form.fields["email"].label = "Подтверждённая личная почта"
    if request.method == "POST" and form.is_valid():
        try:
            begin(request, form.cleaned_data["email"], "reset", None)
            return redirect("reset_finish")
        except CodeError as exc:
            form.add_error(None, str(exc))
    return render(request, "password_form.html", {"form": form, "stage": "reset"})


@never_cache
@sensitive_post_parameters("code", "new_password1", "new_password2")
@require_http_methods(["GET", "POST"])
def reset_finish(request):
    challenge = EmailCode.objects.filter(pk=request.session.get("reset_code"), purpose="reset").first()
    if not challenge:
        return redirect("reset_start")
    data = request.POST if request.method == "POST" else None
    code = CodeForm(data)
    form = SetPasswordForm(None)
    if data is not None and code.is_valid():
        with transaction.atomic():
            user = consume(challenge.pk, "reset", code.cleaned_data["code"])
            if user:
                form = SetPasswordForm(user, data)
                if form.is_valid():
                    form.save(commit=False).save(update_fields=["password"])
                    request.session.pop("reset_code")
                    messages.success(request, "Пароль изменён. Войдите с новым паролем.")
                    return redirect("login")
                # Keep the verified code usable while the owner corrects the password.
                transaction.set_rollback(True)
            else:
                code.add_error("code", "Код неверен или больше не действует.")
    return render(request, "password_form.html", {"form": form, "code_form": code, "stage": "confirm", "address": challenge.address})
