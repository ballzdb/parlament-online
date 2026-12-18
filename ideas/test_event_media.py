from datetime import timedelta
from io import BytesIO

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from accounts.models import User
from .event_media import attach_event_media, youtube_id
from .models import Event, ParliamentPhoto, ParliamentPost


class EventMediaTests(TestCase):
    def setUp(self):
        def user(name, role, verified=True):
            return User.objects.create_user(email=name+'@khul.ukr.education',
                password='TestPassword123!', is_active=True, role=role,
                email_verified_at=timezone.now() if verified else None)
        self.member = user('media-member', User.Role.MEMBER)
        self.student = user('media-student', User.Role.STUDENT)
        self.unverified = user('media-unverified', User.Role.STUDENT, False)
        self.secretary = user('media-secretary', User.Role.SECRETARY)
        self.event = Event.objects.create(title='Майбутній захід', created_by=self.member,
            starts_at=timezone.now()+timedelta(days=2))
        self.past = Event.objects.create(title='Минулий захід', created_by=self.member,
            starts_at=timezone.now()-timedelta(days=2))
        self.video = 'https://www.youtube.com/watch?v=dQw4w9WgXcQ'

    def url(self, event):
        return reverse('ideas:event_media_add', args=[event.pk])

    def post(self, event, status, **kwargs):
        return ParliamentPost.objects.create(author=self.member, event=event,
            title='Матеріали події', body='Опис', status=status,
            published_at=timezone.now() if status == ParliamentPost.Status.PUBLISHED else None, **kwargs)

    def test_media_form_is_bound_to_event_and_requires_material(self):
        self.client.force_login(self.member)
        self.assertContains(self.client.get(self.url(self.event)), 'Додати фото / відео')
        response = self.client.post(self.url(self.event), {'consent':'on'})
        self.assertContains(response, 'Додайте щонайменше одне')
        self.assertFalse(ParliamentPost.objects.exists())
        image = BytesIO()
        Image.new('RGB', (40, 30), 'red').save(image, format='JPEG')
        response = self.client.post(self.url(self.event), {
            'consent':'on', 'event':self.past.pk, 'title':'Підміна', 'kind':'news',
            'video_url':self.video, 'photo_1':SimpleUploadedFile('photo.jpg', image.getvalue(), content_type='image/jpeg'),
        })
        post = ParliamentPost.objects.get()
        self.assertRedirects(response, reverse('ideas:feed_detail', args=[post.pk]))
        self.assertEqual(post.event, self.event)
        self.assertEqual(post.kind, ParliamentPost.Kind.ANNOUNCEMENT)
        self.assertEqual(post.status, ParliamentPost.Status.PENDING)
        self.assertEqual(post.photos.count(), 1)
        self.assertNotEqual(post.title, 'Підміна')
        self.assertEqual(post.video_url, self.video)

    def test_verified_parliamentarians_only(self):
        self.assertEqual(self.client.get(self.url(self.event)).status_code, 302)
        for user in (self.student, self.unverified, self.member):
            if user == self.member:
                user.restricted_until = timezone.now()+timedelta(days=1)
                user.save(update_fields=['restricted_until'])
            self.client.force_login(user)
            self.assertEqual(self.client.post(self.url(self.event), {'video_url':self.video, 'consent':'on'}).status_code, 302 if user == self.unverified else 403)
        self.assertFalse(ParliamentPost.objects.exists())

    def test_home_and_detail_only_show_published_media_to_verified_users(self):
        post = self.post(self.event, ParliamentPost.Status.PENDING, video_url=self.video)
        photo = ParliamentPhoto.objects.create(post=post, data=b'photo', width=40, height=30)
        photo_url = reverse('ideas:feed_photo', args=[photo.pk])
        self.client.force_login(self.student)
        self.assertNotContains(self.client.get('/'), photo_url)
        self.assertNotContains(self.client.get('/'), self.video)
        self.client.force_login(self.secretary)
        self.client.post(reverse('ideas:feed_review', args=[post.pk]),
            {'action':'approve','checked':'on','revision':post.revision})
        self.client.force_login(self.student)
        for url in ('/', reverse('ideas:event_detail', args=[self.event.pk])):
            response = self.client.get(url)
            self.assertContains(response, photo_url)
            self.assertContains(response, 'data-youtube-id="dQw4w9WgXcQ"')
            self.assertNotContains(response, 'https://www.youtube-nocookie.com/embed/')
        self.client.logout()
        self.assertNotContains(self.client.get('/'), photo_url)
        self.assertNotContains(self.client.get('/'), self.video)
        self.client.force_login(self.unverified)
        self.assertRedirects(self.client.get('/'), '/accounts/verification-pending/', fetch_redirect_response=False)
        self.assertNotContains(self.client.get('/'), photo_url)
        self.assertNotContains(self.client.get('/'), self.video)

    def test_recent_past_photo_and_newer_video_are_both_shown(self):
        photo_post = self.post(self.past, ParliamentPost.Status.PUBLISHED)
        photo = ParliamentPhoto.objects.create(post=photo_post, data=b'photo', width=40, height=30)
        video_post = self.post(self.past, ParliamentPost.Status.PUBLISHED, video_url=self.video)
        self.post(self.past, ParliamentPost.Status.PUBLISHED)
        self.post(self.past, ParliamentPost.Status.REJECTED, video_url='https://example.org/rejected')
        self.client.force_login(self.student)
        response = self.client.get('/')
        self.assertContains(response, 'Нещодавні події')
        self.assertContains(response, self.past.title)
        self.assertContains(response, reverse('ideas:feed_photo', args=[photo.pk]))
        self.assertContains(response, self.video)
        self.assertNotContains(response, 'https://example.org/rejected')
        with self.assertNumQueries(3):
            event = attach_event_media(self.student, [self.past])[0]
            self.assertEqual(event.preview_photo_post.pk, photo_post.pk)
            self.assertEqual(event.preview_video_post.pk, video_post.pk)
            self.assertIn('data', event.preview_photo_post.photos.all()[0].get_deferred_fields())

    def test_video_embed_host_allowlist(self):
        for url in (self.video, 'https://youtu.be/dQw4w9WgXcQ', 'https://youtube.com/shorts/dQw4w9WgXcQ'):
            self.assertEqual(youtube_id(url), 'dQw4w9WgXcQ')
        for url in ('https://youtube.com.evil.example/watch?v=dQw4w9WgXcQ',
                    'https://youtube.com@evil.example/watch?v=dQw4w9WgXcQ',
                    'https://youtube.com/watch?v=invalid', 'http://youtu.be/dQw4w9WgXcQ'):
            self.assertEqual(youtube_id(url), '')
