from __future__ import annotations

import re

from django import forms
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.forms import AuthenticationForm

from .models import User
from .utils import is_allowed_email, normalize_email


class RegistrationForm(forms.Form):
    email = forms.EmailField(label='Електронна пошта')
    password = forms.CharField(
        widget=forms.PasswordInput(),
        min_length=8,
        max_length=128,
        label='Пароль',
    )
    display_name = forms.CharField(max_length=120, label='Ім’я')
    school_class = forms.CharField(max_length=12, label='Клас', help_text='Наприклад, 9-А')

    def clean_email(self):
        email = normalize_email(self.cleaned_data.get('email'))
        if not is_allowed_email(email):
            raise forms.ValidationError('Реєстрація доступна лише для пошти @khul.ukr.education.')
        if User.objects.filter(email__iexact=email, email_verified_at__isnull=False).exists():
            raise forms.ValidationError('Користувач з такою поштою вже існує.')
        return email

    def clean(self):
        data = super().clean()
        if data.get('password'):
            candidate = User(email=data.get('email', ''), display_name=data.get('display_name', ''))
            try:
                validate_password(data['password'], candidate)
            except forms.ValidationError as exc:
                self.add_error('password', exc)
        return data

    def clean_school_class(self):
        value = self.cleaned_data['school_class'].replace(' ', '')
        match = re.fullmatch(r'(5|6|7|8|9|10|11)(?:-?([A-Za-zА-Яа-яІіЇїЄєҐґ]))?', value)
        if not match:
            raise forms.ValidationError('Вкажіть клас від 5 до 11, наприклад 9-А.')
        return int(match.group(1)), (match.group(2) or '').upper()


class EmailAuthenticationForm(AuthenticationForm):
    password = forms.CharField(label='Пароль', max_length=128, strip=False, widget=forms.PasswordInput())
    username = forms.EmailField(label='Електронна пошта')
    remember_me = forms.BooleanField(label='Запам’ятати мене на 30 днів', required=False)

    error_messages = {
        **AuthenticationForm.error_messages,
        'invalid_login': 'Невірна пошта або пароль.',
        'inactive': 'Цей обліковий запис неактивний.',
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['username'].widget.attrs.update({'autocomplete': 'email'})
        self.fields['password'].widget.attrs.update({'autocomplete': 'current-password'})

    def clean_username(self):
        return normalize_email(self.cleaned_data['username'])


class PasswordChangeForm(forms.Form):
    new_password = forms.CharField(widget=forms.PasswordInput, min_length=8, max_length=128, label='Новий пароль')
    new_password_confirm = forms.CharField(widget=forms.PasswordInput, min_length=8, max_length=128, label='Підтвердження нового пароля')

    def __init__(self, *args, user=None, require_current=False, **kwargs):
        self.user = user
        self.require_current = require_current
        super().__init__(*args, **kwargs)
        if require_current:
            self.fields['current_password'] = forms.CharField(label='Поточний пароль', widget=forms.PasswordInput(attrs={'autocomplete': 'current-password'}), max_length=128)
            self.order_fields(['current_password', 'new_password', 'new_password_confirm'])

    def clean(self):
        data = super().clean()
        if self.require_current and not self.user.check_password(data.get('current_password') or ''):
            self.add_error('current_password', 'Невірний поточний пароль.')
        new_password = data.get('new_password')
        confirm = data.get('new_password_confirm')
        if new_password and confirm and new_password != confirm:
            self.add_error('new_password_confirm', 'Паролі не співпадають.')
        if new_password:
            try:
                validate_password(new_password, self.user)
            except forms.ValidationError as exc:
                self.add_error('new_password', exc)
        return data



class EmailVerificationForm(PasswordChangeForm):
    """Allow the mailbox owner to confirm/correct pre-registration profile data."""

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, user=user, **kwargs)
        if (user and user.role == User.Role.STUDENT and not user.additional_roles
                and not user.is_staff and not user.is_superuser):
            self.fields['display_name'] = forms.CharField(label='Ім’я', max_length=120, initial=user.display_name)
            self.fields['school_class'] = forms.CharField(label='Клас', max_length=12,
                initial=f'{user.grade or ""}{"-" + user.class_letter if user.class_letter else ""}')
            self.order_fields(['display_name', 'school_class', 'new_password', 'new_password_confirm'])

    def clean_school_class(self):
        return RegistrationForm.clean_school_class(self)
