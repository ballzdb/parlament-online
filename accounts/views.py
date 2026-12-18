from __future__ import annotations

import secrets
import logging
import hashlib
import html
from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate, login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.core.mail import EmailMultiAlternatives
from django.urls import reverse
from django.db import IntegrityError, transaction
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST, require_http_methods
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.contrib.auth.tokens import default_token_generator
from django.utils.http import url_has_allowed_host_and_scheme
from django.core.exceptions import PermissionDenied

from app.permissions import requires_roles

from .forms import EmailAuthenticationForm, EmailVerificationForm, PasswordChangeForm, RegistrationForm
from .models import AuditLog, EmailVerification, PRIMARY_ADMIN_EMAIL, User
from .utils import normalize_email
from .security import clear, consume, count, may_write, primary_admin

logger = logging.getLogger(__name__)


VERIFICATION_LIFETIME = timedelta(minutes=30)
VERIFICATION_RESEND_COOLDOWN = 60


def _send_verification_email(request, user):
    now = timezone.now()
    with transaction.atomic():
        user = User.objects.select_for_update().get(pk=user.pk)
        if not user.is_active or user.email_verified_at:
            return False
        verification, _ = EmailVerification.objects.get_or_create(
            user=user,
            defaults={"code_hash": "", "expires_at": now, "last_sent_at": now - timedelta(minutes=2)},
        )
        if verification.last_sent_at > now - timedelta(seconds=VERIFICATION_RESEND_COOLDOWN):
            return False
        token = secrets.token_urlsafe(32)
        verification.code_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
        verification.expires_at = now + VERIFICATION_LIFETIME
        verification.last_sent_at = now
        verification.attempts_used = 0
        verification.save(update_fields=["code_hash", "expires_at", "last_sent_at", "attempts_used"])

    verify_url = request.build_absolute_uri(
        reverse("accounts:verify_email", kwargs={"user_id": user.pk, "token": token})
    )
    safe_email = html.escape(user.email)
    text_body = (
        f"Вітаємо! Підтвердіть електронну пошту для Parlament.Online: {verify_url}\n"
        "Посилання дійсне 30 хвилин. Якщо ви не реєструвалися, просто проігноруйте цей лист."
    )
    html_body = (
        '<div style="font-family:Arial,sans-serif;max-width:560px;margin:auto;color:#172b43">'
        '<h2>Підтвердження електронної пошти</h2>'
        f'<p>Вітаємо, {safe_email}!</p>'
        '<p>Натисніть кнопку нижче та встановіть власний пароль, щоб підтвердити адресу й активувати доступ до Parlament.Online.</p>'
        f'<p><a href="{html.escape(verify_url, quote=True)}" '
        'style="display:inline-block;padding:12px 20px;background:#174b83;color:#fff;'
        'text-decoration:none;border-radius:8px">Підтвердити пошту</a></p>'
        '<p>Посилання дійсне 30 хвилин. Якщо ви не реєструвалися, проігноруйте цей лист.</p>'
        '</div>'
    )
    message = EmailMultiAlternatives(
        subject="Підтвердіть електронну пошту — Parlament.Online",
        body=text_body,
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=[user.email],
    )
    message.attach_alternative(html_body, "text/html")
    message.send()
    return True


def verification_pending(request):
    user_id = request.session.get("pending_email_verification_user_id")
    user = User.objects.filter(pk=user_id, is_active=True).first() if user_id else None
    if user is None or user.email_verified_at:
        return redirect("accounts:login")
    return render(request, "accounts/verification_pending.html", {"email": user.email})


def resend_verification_email(request):
    if request.method != "POST":
        return redirect("accounts:verification_pending")
    user_id = request.session.get("pending_email_verification_user_id")
    user = User.objects.filter(pk=user_id, is_active=True).first() if user_id else None
    if user is None or user.email_verified_at:
        messages.error(request, "Не вдалося знайти обліковий запис для підтвердження.")
        return redirect("accounts:login")
    if not consume("verification-send-ip", request.META.get("REMOTE_ADDR", "unknown"), 1000, 3600) or not consume("verification-send-user", str(user.pk), 8, 3600):
        messages.error(request, "Забагато запитів. Спробуйте пізніше.")
        return redirect("accounts:verification_pending")
    try:
        sent = _send_verification_email(request, user)
    except Exception:
        logger.warning("Could not resend email verification")
        messages.error(request, "Не вдалося надіслати лист. Спробуйте пізніше.")
    else:
        if sent:
            messages.success(request, "Лист із посиланням для підтвердження надіслано.")
        else:
            messages.info(request, "Зачекайте хвилину перед повторним надсиланням.")
    return redirect("accounts:verification_pending")


def _valid_verification(user, verification, token):
    return bool(user and verification and user.is_active and not user.email_verified_at
                and verification.expires_at > timezone.now()
                and len(token) <= 128
                and secrets.compare_digest(verification.code_hash, hashlib.sha256(token.encode()).hexdigest()))


@never_cache
@sensitive_post_parameters()
@require_http_methods(["GET", "POST"])
def verify_email(request, user_id, token):
    # Email link scanners and GET requests must never activate accounts.
    user = User.objects.filter(pk=user_id, is_active=True).first()
    verification = EmailVerification.objects.filter(user=user).first() if user else None
    if not _valid_verification(user, verification, token):
        messages.error(request, "Посилання недійсне або прострочене. Запросіть новий лист.")
        if user and request.session.get("pending_email_verification_user_id") == user.pk and not user.email_verified_at:
            return redirect("accounts:verification_pending")
        return redirect("accounts:login")
    form = EmailVerificationForm(request.POST or None, user=user)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            user = User.objects.select_for_update().filter(pk=user_id, is_active=True).first()
            verification = EmailVerification.objects.select_for_update().filter(user=user).first() if user else None
            if not _valid_verification(user, verification, token):
                messages.error(request, "Посилання вже використано або прострочене.")
                return redirect("accounts:login")
            # The mailbox owner selects the password here. Any pre-registration
            # password becomes invalid, regardless of who started registration.
            user.set_password(form.cleaned_data["new_password"])
            user.email_verified_at = timezone.now()
            user.must_change_password = False
            fields = ["password", "email_verified_at", "must_change_password"]
            if "school_class" in form.cleaned_data:
                user.display_name = form.cleaned_data["display_name"]
                user.grade, user.class_letter = form.cleaned_data["school_class"]
                fields.extend(["display_name", "grade", "class_letter"])
            user.save(update_fields=fields)
            verification.delete()
            AuditLog.objects.create(action="email_verified", email=user.email, user=user)
        if request.user.is_authenticated:
            logout(request)
        request.session.pop("pending_email_verification_user_id", None)
        messages.success(request, "Пошту підтверджено. Тепер увійдіть зі своїм паролем.")
        return redirect("accounts:login")
    return render(request, "accounts/verify_email.html", {"form": form})


@sensitive_post_parameters()
@require_http_methods(["GET", "POST"])
def register_view(request):
    if request.method == 'POST':
        ip = request.META.get('REMOTE_ADDR', 'unknown')
        if not consume('registration-ip', ip, 1000, 3600):
            messages.error(request, 'Забагато запитів. Спробуйте пізніше.')
            return render(request, 'accounts/register.html', {'form': RegistrationForm()})
        form = RegistrationForm(request.POST)
        if form.is_valid():
            email = normalize_email(form.cleaned_data['email'])
            if email == PRIMARY_ADMIN_EMAIL:
                form.add_error('email', 'Цей обліковий запис створюється лише через захищену консоль сервера.')
                return render(request, 'accounts/register.html', {'form': form})
            if not consume('registration-email', email, 8, 3600):
                messages.error(request, 'Забагато запитів. Спробуйте пізніше.')
                return render(request, 'accounts/register.html', {'form': form})
            try:
                with transaction.atomic():
                    existing = User.objects.select_for_update().filter(email__iexact=email).first()
                    if existing and (existing.email_verified_at or existing.is_staff or existing.is_superuser
                                     or existing.role != User.Role.STUDENT or existing.additional_roles):
                        form.add_error('email', 'Не вдалося створити обліковий запис. Спробуйте увійти або зверніться до секретаря.')
                        return render(request, 'accounts/register.html', {'form': form})
                    user = existing or User(email=email)
                    if not existing or not existing.is_active:
                        user.email = email
                        user.display_name = form.cleaned_data['display_name'].strip()
                        user.grade, user.class_letter = form.cleaned_data['school_class']
                        user.set_password(form.cleaned_data['password'])
                        user.is_active = True
                        user.must_change_password = False
                        user.save()
                    # An active unverified registration is never overwritten by
                    # unauthenticated retries. Its mailbox owner can select a password.
            except IntegrityError:
                form.add_error('email', 'Спробуйте ще раз або скористайтеся посиланням із пошти.')
                return render(request, 'accounts/register.html', {'form': form})
            request.session['pending_email_verification_user_id'] = user.pk
            try:
                _send_verification_email(request, user)
                messages.success(request, 'Перевірте пошту та завершіть підтвердження.')
            except Exception:
                logger.warning('Could not send registration verification email')
                messages.error(request, 'Не вдалося надіслати лист. Спробуйте повторно надіслати його нижче.')
            return redirect('accounts:verification_pending')
    else:
        form = RegistrationForm()
    return render(request, 'accounts/register.html', {'form': form})


def _safe_next(request):
    value = request.POST.get('next') or request.GET.get('next') or ''
    return value if url_has_allowed_host_and_scheme(value, {request.get_host()},
            require_https=request.is_secure()) else ''


@sensitive_post_parameters()
@require_http_methods(["GET", "POST"])
def login_view(request):
    login_error_reason = None
    destination = _safe_next(request)
    form = EmailAuthenticationForm()
    if request.method == 'POST':
        email = normalize_email(request.POST.get('username', ''))[:254]
        ip = request.META.get('REMOTE_ADDR', 'unknown')
        form = EmailAuthenticationForm(request, data=request.POST)
        if not consume('login-ip', ip, 1200, 900) or not consume('login-account', email, 5, 900):
            login_error_reason = 'Аккаунт заблоковано на 15 хвилин.' if settings.ENV == 'dev' else 'Невірна пошта або пароль. Спробуйте пізніше.'
            form = EmailAuthenticationForm()
        elif form.is_valid():
            user = form.get_user()
            clear('login-account', email)
            if not user.email_verified_at:
                request.session['pending_email_verification_user_id'] = user.pk
                messages.warning(request, 'Спочатку підтвердіть електронну пошту.')
                try:
                    _send_verification_email(request, user)
                except Exception:
                    logger.warning('Could not send login verification email')
                    messages.error(request, 'Не вдалося надіслати лист. Скористайтеся повторним надсиланням.')
                return redirect('accounts:verification_pending')
            login(request, user)
            if user.must_change_password:
                messages.warning(request, 'Спочатку змініть тимчасовий пароль.')
                return redirect('accounts:profile')
            if primary_admin(user):
                request.session.set_expiry(60 * 60 * 8)
            elif form.cleaned_data.get('remember_me'):
                request.session.set_expiry(60 * 60 * 24 * 30)
            else:
                request.session.set_expiry(0)
            user.last_seen_at = timezone.now()
            user.save(update_fields=['last_seen_at'])
            messages.success(request, 'Вітаємо! Ви увійшли в систему.')
            return redirect(destination or 'home')
        else:
            login_error_reason = 'Невірна пошта або пароль.'
            if settings.ENV == 'dev' and count('login-account', email) >= 5:
                login_error_reason = 'Аккаунт заблоковано на 15 хвилин.'
    return render(request, 'accounts/login.html', {'form': form, 'login_error_reason': login_error_reason, 'next': destination})


@require_POST
def logout_view(request):
    logout(request)
    messages.info(request, 'Ви вийшли з облікового запису.')
    return redirect('home')


def _ordinary_reset_user(user):
    return bool(user and user.is_active and user.email_verified_at
                and user.email.casefold() != PRIMARY_ADMIN_EMAIL.casefold()
                and not user.is_staff and not user.is_superuser
                and user.role == User.Role.STUDENT and not user.additional_roles)


@login_required
@requires_roles(User.Role.SECRETARY)
def request_password_reset(request):
    if request.method == 'POST':
        if not may_write(request.user):
            raise PermissionDenied
        email = normalize_email(request.POST.get('email'))[:254]
        user = User.objects.filter(email__iexact=email).first()
        if not _ordinary_reset_user(user):
            messages.error(request, 'Для цього облікового запису зверніться до адміністратора.')
        elif not consume('reset-actor', str(request.user.pk), 50, 3600) or not consume('reset-target', str(user.pk), 3, 3600):
            messages.error(request, 'Забагато запитів. Спробуйте пізніше.')
        else:
            token = default_token_generator.make_token(user)
            url = request.build_absolute_uri(reverse('accounts:reset_password', args=[user.pk, token]))
            try:
                EmailMultiAlternatives(
                    'Відновлення пароля — Parlament.Online',
                    f'Встановіть новий пароль за посиланням: {url}\nПосилання дійсне 30 хвилин. Якщо ви не просили відновлення, проігноруйте лист.',
                    settings.DEFAULT_FROM_EMAIL, [user.email],
                ).send()
            except Exception:
                logger.warning('Could not send password reset email')
                messages.error(request, 'Не вдалося надіслати лист. Пароль не змінено.')
            else:
                AuditLog.objects.create(action='password_reset_requested', email=user.email, user=user)
                messages.success(request, 'Посилання надіслано на шкільну пошту учня. Поточний пароль залишився чинним.')
        return redirect('accounts:reset_request')
    return render(request, 'accounts/reset_request.html')


@never_cache
@sensitive_post_parameters()
@require_http_methods(["GET", "POST"])
def reset_password(request, user_id, token):
    user = User.objects.filter(pk=user_id).first()
    if not _ordinary_reset_user(user) or not default_token_generator.check_token(user, token):
        messages.error(request, 'Посилання недійсне або прострочене.')
        return redirect('accounts:login')
    form = PasswordChangeForm(request.POST or None, user=user)
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            user = User.objects.select_for_update().filter(pk=user_id).first()
            if not _ordinary_reset_user(user) or not default_token_generator.check_token(user, token):
                return redirect('accounts:login')
            user.set_password(form.cleaned_data['new_password'])
            user.must_change_password = False
            user.save(update_fields=['password', 'must_change_password'])
            AuditLog.objects.create(action='password_reset', email=user.email, user=user)
        if request.user.is_authenticated:
            logout(request)
        messages.success(request, 'Пароль оновлено. Увійдіть з новим паролем.')
        return redirect('accounts:login')
    return render(request, 'accounts/reset_password.html', {'form': form})


@login_required
@sensitive_post_parameters()
def profile_view(request):
    form = PasswordChangeForm(request.POST or None, user=request.user, require_current=not request.user.must_change_password)
    if request.method == 'POST' and not consume('profile-password', str(request.user.pk), 10, 900):
        messages.error(request, 'Забагато запитів. Спробуйте пізніше.')
    elif request.method == 'POST' and form.is_valid():
        request.user.set_password(form.cleaned_data['new_password'])
        request.user.must_change_password = False
        request.user.save(update_fields=['password', 'must_change_password'])
        update_session_auth_hash(request, request.user)
        messages.success(request, 'Пароль успішно змінено.')
        return redirect('accounts:profile')
    return render(request, 'accounts/profile.html', {'user': request.user, 'form': form})


@login_required
def role_management(request):
    if not primary_admin(request.user) or (request.method == 'POST' and not may_write(request.user)):
        raise PermissionDenied

    role_choices = list(User.Role.choices)
    if request.method == 'POST':
        try:
            target_id = int(request.POST.get('user_id', ''))
        except (TypeError, ValueError):
            target_id = None
        target = User.objects.filter(pk=target_id, is_active=True).first() if target_id else None
        selected_roles = list(dict.fromkeys(request.POST.getlist('roles') or [request.POST.get('role', '')]))
        allowed_roles = {choice.value for choice in User.Role}
        if target is None:
            messages.error(request, 'Активного користувача не знайдено.')
        elif not selected_roles or any(role not in allowed_roles for role in selected_roles):
            messages.error(request, 'Оберіть щонайменше одну коректну роль.')
        else:
            previous_roles = target.roles_display
            target.role = selected_roles[0]
            target.additional_roles = selected_roles[1:]
            if target.pk == request.user.pk:
                # Application roles are independent from the primary administrator's privileges.
                target.save(update_fields=['role', 'additional_roles'])
            else:
                target.is_staff = False
                target.is_superuser = False
                target.save(update_fields=['role', 'additional_roles', 'is_staff', 'is_superuser'])
            AuditLog.objects.create(
                action='role_changed', email=target.email, user=target,
                details=f'{previous_roles} -> {target.roles_display}; changed_by={request.user.email}',
            )
            messages.success(request, f'Ролі користувача {target.email} оновлено.')
        return redirect('accounts:role_management')

    users = User.objects.filter(is_active=True).exclude(
        email__iexact=PRIMARY_ADMIN_EMAIL
    ).order_by('grade', 'class_letter', 'email')
    return render(request, 'accounts/role_management.html', {'users': users, 'role_choices': role_choices, 'primary_admin': request.user})
