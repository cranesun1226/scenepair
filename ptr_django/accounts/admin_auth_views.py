"""비밀번호 확인만으로는 Django 로그인 세션을 발급하지 않는 관리자 인증."""

import time
from urllib.parse import urlsplit

import pyotp
import segno
from django import forms
from django.conf import settings
from django.contrib import admin, messages
from django.contrib.auth import authenticate, get_user_model, login, logout
from django.db import transaction
from django.http import HttpResponseRedirect
from django.template.response import TemplateResponse
from django.urls import reverse
from django.utils import timezone
from django.utils.crypto import constant_time_compare
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_http_methods, require_POST

from config.admin_route import is_admin_path

from .admin_security import (
    audit,
    clear_account_limit,
    consume_factor,
    decrypt_secret,
    digest,
    encrypt_secret,
    mark_verified,
    matching_step,
    new_recovery_codes,
    recent_auth,
    reserve_auth_attempt,
)
from .models import AdminCredential


class SecurityForm(forms.Form):
    def __init__(self, *args, **kwargs):
        kwargs.setdefault("label_suffix", "")
        super().__init__(*args, **kwargs)


class PasswordForm(SecurityForm):
    username = forms.CharField(
        label="계정명",
        max_length=150,
        widget=forms.TextInput(attrs={"autocomplete": "username", "autofocus": True}),
    )
    password = forms.CharField(
        label="비밀번호",
        max_length=4096,
        strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}),
    )


class FactorForm(SecurityForm):
    token = forms.CharField(
        label="인증 코드 또는 복구 코드",
        max_length=64,
        widget=forms.TextInput(attrs={"autocomplete": "one-time-code", "autofocus": True}),
    )


class EnrollmentForm(SecurityForm):
    invitation = forms.CharField(
        label="MFA 등록 코드",
        max_length=128,
        widget=forms.PasswordInput(attrs={"autocomplete": "off"}),
    )


class ReauthForm(FactorForm):
    password = forms.CharField(
        label="현재 비밀번호",
        max_length=4096,
        strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}),
    )


def safe_next(request, raw):
    if raw and url_has_allowed_host_and_scheme(
        raw, {request.get_host()}, require_https=request.is_secure()
    ):
        parts = urlsplit(raw)
        if is_admin_path(parts.path):
            return parts.path + ("?" + parts.query if parts.query else "")
    return reverse("admin:index")


def page(request, form, title, *, stage, status=200, **context):
    request.current_app = admin.site.name
    return TemplateResponse(
        request,
        "admin/security_auth.html",
        {
            **admin.site.each_context(request),
            "title": title,
            "form": form,
            "stage": stage,
            "next": safe_next(request, request.POST.get("next", request.GET.get("next", ""))),
            **context,
        },
        status=status,
    )


def limited(request, username, form, title, stage):
    retry = reserve_auth_attempt(request, username)
    if not retry:
        return None
    form.add_error(None, "인증 시도가 많습니다. 잠시 후 다시 시도해 주세요.")
    response = page(request, form, title, stage=stage, status=429)
    response["Retry-After"] = str(retry)
    return response


def pending_user(request):
    pending = request.session.get("admin_pending", {})
    if not 0 <= time.time() - pending.get("at", 0) < settings.ADMIN_PENDING_SECONDS:
        return None
    user = (
        get_user_model()
        .objects.filter(pk=pending.get("user"), is_active=True, is_staff=True)
        .first()
    )
    if user is None or not constant_time_compare(
        user.get_session_auth_hash(), pending.get("auth_hash", "")
    ):
        return None
    credential = AdminCredential.objects.filter(user=user).first()
    if credential is None or credential.version != pending.get("version"):
        return None
    return user


def finish_login(request, user, credential, factor):
    destination = safe_next(request, request.session.get("admin_pending", {}).get("next", ""))
    login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    request.session.pop("admin_pending", None)
    request.session.pop("admin_setup", None)
    if factor == "recovery":
        credential.version += 1
        credential.save(update_fields=["version"])
        audit("recovery_used", request=request)
        messages.warning(
            request,
            "복구 코드를 사용했습니다. 인증 기기를 잃었다면 담당자에게 MFA 재등록을 요청해 주세요.",
        )
    mark_verified(request, credential)
    clear_account_limit(user.get_username())
    audit("login_succeeded", request=request)
    if credential.emergency:
        audit("emergency_login", request=request)
    return HttpResponseRedirect(destination)


@never_cache
@csrf_protect
@require_http_methods(["GET", "POST"])
@sensitive_post_parameters()
@sensitive_variables()
def login_view(request):
    if getattr(request, "admin_verified", False):
        return HttpResponseRedirect(reverse("admin:index"))
    form = PasswordForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        username = form.cleaned_data["username"]
        blocked = limited(request, username, form, "운영 센터 로그인", "password")
        if blocked:
            return blocked
        user = authenticate(request, username=username, password=form.cleaned_data["password"])
        credential = AdminCredential.objects.filter(user=user).first() if user else None
        if user is not None and user.is_active and user.is_staff and credential is not None:
            # 일반 포털의 로그인 쿠키와 완전히 별개인, 5분짜리 미인증 세션이다.
            request.session.flush()
            request.session["admin_pending"] = {
                "user": user.pk,
                "at": time.time(),
                "auth_hash": user.get_session_auth_hash(),
                "version": credential.version,
                "next": safe_next(request, request.POST.get("next", "")),
            }
            request.session.set_expiry(settings.ADMIN_PENDING_SECONDS)
            audit("password_verified", request=request, actor=user)
            return HttpResponseRedirect(reverse("admin:security_mfa"))
        audit("password_failed", request=request, subject=digest("login", username))
        form.add_error(
            None, "계정 또는 비밀번호를 확인해 주세요. 운영 계정 등록은 담당자에게 문의해 주세요."
        )
    return page(request, form, "운영 센터 로그인", stage="password")


@never_cache
@csrf_protect
@require_http_methods(["GET", "POST"])
@sensitive_post_parameters()
@sensitive_variables()
def mfa_view(request):
    user = pending_user(request)
    if user is None:
        request.session.pop("admin_pending", None)
        request.session.pop("admin_setup", None)
        return HttpResponseRedirect(reverse("admin:login"))
    credential = AdminCredential.objects.get(user=user)
    setup = request.session.get("admin_setup", {})
    stage = "factor" if credential.confirmed_at else ("enroll_finish" if setup else "enroll_start")
    form_class = EnrollmentForm if stage == "enroll_start" else FactorForm
    form = form_class(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        blocked = limited(request, user.get_username(), form, "운영 센터 본인 확인", stage)
        if blocked:
            return blocked
        with transaction.atomic():
            credential = AdminCredential.objects.select_for_update().get(user=user)
            if credential.version != request.session["admin_pending"]["version"]:
                return HttpResponseRedirect(reverse("admin:login"))
            if stage == "factor":
                factor = consume_factor(credential, form.cleaned_data["token"])
                if factor:
                    return finish_login(request, user, credential, factor)
            elif credential.confirmed_at is None:
                invitation_valid = bool(
                    credential.enrollment_hash
                    and credential.enrollment_expires_at
                    and credential.enrollment_expires_at > timezone.now()
                )
                if (
                    stage == "enroll_start"
                    and invitation_valid
                    and constant_time_compare(
                        digest("enroll", form.cleaned_data["invitation"]),
                        credential.enrollment_hash,
                    )
                ):
                    request.session["admin_setup"] = {
                        "secret": encrypt_secret(pyotp.random_base32()),
                        "invitation": credential.enrollment_hash,
                    }
                    return HttpResponseRedirect(reverse("admin:security_mfa"))
                if (
                    stage == "enroll_finish"
                    and invitation_valid
                    and constant_time_compare(
                        setup.get("invitation", ""), credential.enrollment_hash
                    )
                ):
                    step = matching_step(
                        decrypt_secret(setup["secret"]), form.cleaned_data["token"]
                    )
                    if step is not None:
                        codes, hashes = new_recovery_codes()
                        credential.secret = setup["secret"]
                        credential.last_step = step
                        credential.confirmed_at = timezone.now()
                        credential.recovery_hashes = hashes
                        credential.enrollment_hash = ""
                        credential.enrollment_expires_at = None
                        credential.save()
                        audit("mfa_enrolled", request=request, actor=user)
                        response = finish_login(request, user, credential, "totp")
                        # 복구 코드 원문은 이 응답에서만 표시한다. 세션·DB·로그에 저장하지 않는다.
                        return page(
                            request,
                            None,
                            "복구 코드를 보관해 주세요",
                            stage="recovery_codes",
                            recovery_codes=codes,
                            continue_url=response.url,
                        )
            audit("mfa_failed", request=request, actor=user)
        form.add_error(None, "인증 정보를 확인해 주세요. 사용한 코드는 다시 사용할 수 없습니다.")
    context = {}
    if stage == "enroll_finish":
        secret = decrypt_secret(setup["secret"])
        uri = pyotp.TOTP(secret).provisioning_uri(
            name=user.get_username(), issuer_name="Porturun 운영 센터"
        )
        context = {"setup_secret": secret, "qr_uri": segno.make(uri).svg_data_uri(scale=4)}
    return page(request, form, "운영 센터 본인 확인", stage=stage, **context)


@never_cache
@csrf_protect
@require_http_methods(["GET", "POST"])
@sensitive_post_parameters()
@sensitive_variables()
def reauth_view(request):
    if not getattr(request, "admin_verified", False):
        return HttpResponseRedirect(reverse("admin:login"))
    if recent_auth(request):
        return HttpResponseRedirect(
            safe_next(request, request.POST.get("next", request.GET.get("next", "")))
        )
    form = ReauthForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        succeeded, retry = verify_reauthentication(request, form)
        if succeeded:
            return HttpResponseRedirect(safe_next(request, request.POST.get("next", "")))
        if retry:
            response = page(request, form, "민감 작업 본인 확인", stage="reauth", status=429)
            response["Retry-After"] = str(retry)
            return response
    return page(request, form, "민감 작업 본인 확인", stage="reauth")


@sensitive_variables()
def verify_reauthentication(request, form):
    """일반 재인증과 로고 최종 제출이 동일한 시도 제한·코드 소비 경계를 사용한다."""
    user = request.user
    retry = reserve_auth_attempt(request, user.get_username())
    if retry:
        form.add_error(None, "인증 시도가 많습니다. 잠시 후 다시 시도해 주세요.")
        return False, retry
    with transaction.atomic():
        credential = AdminCredential.objects.select_for_update().get(user=user)
        valid_generation = credential.version == request.session["admin_auth"]["version"]
        factor = (
            consume_factor(credential, form.cleaned_data["token"])
            if valid_generation and user.check_password(form.cleaned_data["password"])
            else None
        )
        if factor:
            if factor == "recovery":
                credential.version += 1
                credential.save(update_fields=["version"])
                audit("recovery_used", request=request)
            state = request.session["admin_auth"]
            state["reauth"], state["version"] = time.time(), credential.version
            request.session["admin_auth"] = state
            request.session.cycle_key()
            clear_account_limit(user.get_username())
            audit("reauth_succeeded", request=request)
            return True, 0
        audit("reauth_failed", request=request)
    form.add_error(None, "비밀번호와 인증 코드를 확인해 주세요.")
    return False, 0


@never_cache
@csrf_protect
@require_POST
def logout_view(request):
    if getattr(request, "admin_verified", False):
        audit("logout", request=request)
    logout(request)
    request.admin_verified = False
    return HttpResponseRedirect(reverse("admin:login"))
