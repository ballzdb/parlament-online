from io import BytesIO
from urllib.parse import urlsplit

from django import forms
from PIL import Image, ImageOps, UnidentifiedImageError
from django.utils import timezone

from .models import Event, ParliamentPost


MAX_PHOTO_INPUT = 4 * 1024 * 1024
MAX_PHOTO_OUTPUT = 300 * 1024


def prepare_photo(upload):
    if upload.size > MAX_PHOTO_INPUT:
        raise forms.ValidationError('Фото має бути не більше 4 МБ.')
    try:
        with Image.open(upload) as source:
            if source.format not in {'JPEG', 'PNG', 'WEBP'} or getattr(source, 'is_animated', False):
                raise forms.ValidationError('Дозволено лише звичайні фото JPEG, PNG або WebP.')
            if source.width * source.height > 16_000_000:
                raise forms.ValidationError('Фото занадто велике. Максимум 16 мегапікселів.')
            source.load()
            oriented = ImageOps.exif_transpose(source).convert('RGBA')
            oriented.thumbnail((1440, 1440))
            # Rebuild pixel data without EXIF, GPS, ICC or embedded metadata.
            clean = Image.new('RGB', oriented.size, 'white')
            clean.paste(oriented, mask=oriented.getchannel('A'))
            for size in (1440, 1080, 800):
                clean.thumbnail((size, size))
                for quality in (82, 70, 58):
                    output = BytesIO()
                    clean.save(output, format='JPEG', quality=quality, optimize=True)
                    if output.tell() <= MAX_PHOTO_OUTPUT:
                        return output.getvalue(), clean.width, clean.height
    except (OSError, ValueError, SyntaxError, UnidentifiedImageError, Image.DecompressionBombError) as exc:
        raise forms.ValidationError('Не вдалося прочитати зображення.') from exc
    raise forms.ValidationError('Не вдалося стиснути фото. Оберіть інше зображення.')


def clean_https(value):
    if not value:
        return ''
    try:
        parts = urlsplit(value)
        if parts.scheme != 'https' or not parts.hostname or parts.username or parts.password:
            raise ValueError
        _ = parts.port
    except ValueError as exc:
        raise forms.ValidationError('Вкажіть коректне HTTPS-посилання без облікових даних.') from exc
    return value


class ParliamentPostForm(forms.ModelForm):
    photo_1 = forms.FileField(label='Фото 1', required=False)
    photo_2 = forms.FileField(label='Фото 2', required=False)
    photo_3 = forms.FileField(label='Фото 3', required=False)
    remove_photos = forms.BooleanField(label='Видалити попередні фото', required=False)
    consent = forms.BooleanField(label='Підтверджую, що матеріали дозволено поширювати серед учнів і вони не містять чутливих даних або інформації про поточне місце перебування учнів.')
    revision = forms.IntegerField(required=False, min_value=1, widget=forms.HiddenInput)

    class Meta:
        model = ParliamentPost
        fields = ['kind', 'title', 'body', 'event', 'video_url', 'link_url']
        labels = {
            'kind': 'Тип публікації', 'title': 'Заголовок', 'body': 'Текст',
            'event': 'Пов’язана подія (необов’язково)',
            'video_url': 'Посилання на відео (HTTPS)',
            'link_url': 'Додаткове посилання (HTTPS)',
        }
        widgets = {'body': forms.Textarea(attrs={'rows': 6, 'maxlength': 4000})}

    def __init__(self, *args, media_event=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.media_event = media_event
        self.fields['event'].queryset = Event.objects.order_by('-starts_at', '-pk')
        if self.instance.pk:
            self.fields['revision'].required = True
            self.initial['revision'] = self.instance.revision
        else:
            self.fields.pop('remove_photos')
            self.fields.pop('revision')
        if media_event is not None:
            self.initial.update(event=media_event.pk, title=f'Матеріали: {media_event.title}'[:150],
                                kind=ParliamentPost.Kind.ANNOUNCEMENT if media_event.starts_at >= timezone.now() else ParliamentPost.Kind.REPORT)
            self.fields['event'].queryset = Event.objects.filter(pk=media_event.pk)
            for name in ('event', 'title', 'kind'):
                self.fields[name].disabled = True
                self.fields[name].widget = forms.HiddenInput()
            self.fields['body'].required = False
            self.fields['body'].label = 'Підпис до матеріалів (необов’язково)'
            self.fields['body'].widget.attrs['rows'] = 3
        for name in ('photo_1', 'photo_2', 'photo_3'):
            self.fields[name].widget.attrs['accept'] = 'image/jpeg,image/png,image/webp'

    def clean_body(self):
        body = self.cleaned_data['body']
        return body or 'Матеріали до події.' if self.media_event is not None else body

    def clean_video_url(self):
        return clean_https(self.cleaned_data['video_url'])

    def clean_link_url(self):
        return clean_https(self.cleaned_data['link_url'])

    def clean(self):
        result = super().clean()
        self.prepared_photos = []
        if len(self.files) > 3 or sum(len(v) for _, v in self.files.lists()) > 3:
            raise forms.ValidationError('Можна додати не більше трьох фото.')
        for field in ('photo_1', 'photo_2', 'photo_3'):
            upload = result.get(field)
            if upload:
                try:
                    self.prepared_photos.append(prepare_photo(upload))
                except forms.ValidationError as exc:
                    self.add_error(field, exc)
        if self.media_event is not None and not (self.prepared_photos or result.get('video_url') or result.get('link_url')):
            raise forms.ValidationError('Додайте щонайменше одне фото, відео або посилання.')
        return result
