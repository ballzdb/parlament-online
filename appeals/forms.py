from __future__ import annotations

from django import forms

from .models import Appeal


class AppealForm(forms.ModelForm):
    body = forms.CharField(label='Повідомлення', max_length=4000, widget=forms.Textarea(attrs={'rows': 6}))

    class Meta:
        model = Appeal
        fields = ['kind', 'subject', 'body', 'visibility']
        labels = {
            'kind': 'Тип звернення',
            'subject': 'Тема',
            'body': 'Повідомлення',
            'visibility': 'Видимість',
        }
        widgets = {
            'body': forms.Textarea(attrs={'rows': 6}),
        }

    def clean_kind(self):
        kind = self.cleaned_data['kind']
        if kind == Appeal.Kind.MODERATION and self.initial.get('kind') != Appeal.Kind.MODERATION:
            raise forms.ValidationError('Оскаржити можна лише конкретне рішення щодо власної відхиленої ідеї.')
        return kind


class AppealStaffForm(forms.ModelForm):
    public_answer = forms.CharField(label='Відповідь автору', required=False, max_length=4000, widget=forms.Textarea(attrs={'rows': 5}))

    class Meta:
        model = Appeal
        fields = ['status', 'public_answer', 'public_approved']
        labels = {
            'status': 'Стан звернення',
            'public_answer': 'Відповідь автору',
            'public_approved': 'Дозволити публікацію після перевірки тексту й відповіді',
        }
        widgets = {
            'public_answer': forms.Textarea(attrs={'rows': 5}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.visibility != Appeal.Visibility.PUBLIC:
            self.fields.pop('public_approved', None)

    def clean(self):
        data = super().clean()
        if self.instance.visibility != Appeal.Visibility.PUBLIC:
            self.instance.public_approved = False
        return data
