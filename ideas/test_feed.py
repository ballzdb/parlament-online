from datetime import timedelta
from io import BytesIO

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from accounts.models import User
from .models import Event, ParliamentPhoto, ParliamentPost


class ParliamentFeedTests(TestCase):
    def setUp(self):
        def user(name, role, verified=True):
            return User.objects.create_user(email=name+'@khul.ukr.education', password='TestPassword123!',
                role=role, is_active=True, email_verified_at=timezone.now() if verified else None)
        self.student = user('student', User.Role.STUDENT)
        self.member = user('member', User.Role.MEMBER)
        self.other = user('other', User.Role.MEMBER)
        self.secretary = user('secretary', User.Role.SECRETARY)
        self.unverified = user('unverified', User.Role.STUDENT, False)
        self.event = Event.objects.create(title='Захід', starts_at=timezone.now()+timedelta(days=1), created_by=self.member)

    def url(self, action, pk=None):
        return reverse('ideas:feed'+('_'+action if action else ''), args=[pk] if pk else [])

    def payload(self, **kwargs):
        return dict(kind='report', title='Звіт парламенту', body='Тестовий матеріал',
                    event=self.event.pk, video_url='https://www.youtube.com/watch?v=example',
                    link_url='https://example.org/report', consent='on', **kwargs)

    def photo(self):
        stream = BytesIO()
        exif = Image.Exif()
        exif[270] = 'private metadata'
        Image.new('RGB', (1600, 800), 'red').save(stream, format='JPEG', exif=exif)
        return SimpleUploadedFile('photo.jpg', stream.getvalue(), content_type='image/jpeg')

    def create_post(self):
        self.client.force_login(self.member)
        response = self.client.post(self.url('create'), self.payload(photo_1=self.photo()))
        self.assertEqual(response.status_code, 302)
        post = ParliamentPost.objects.get()
        self.assertEqual(post.status, ParliamentPost.Status.PENDING)
        return post

    def approve(self, post):
        self.client.force_login(self.secretary)
        response = self.client.post(self.url('review', post.pk), {'action':'approve','revision':post.revision,'checked':'on'})
        self.assertEqual(response.status_code, 302)
        post.refresh_from_db()
        self.assertEqual(post.status, ParliamentPost.Status.PUBLISHED)

    def test_create_review_visibility_and_private_photo(self):
        post = self.create_post()
        photo = post.photos.get()
        self.assertLessEqual(len(photo.data), 300*1024)
        with Image.open(BytesIO(bytes(photo.data))) as result:
            self.assertEqual(result.format, 'JPEG')
            self.assertFalse(result.getexif())
            self.assertLessEqual(result.width, 1440)
        self.client.force_login(self.student)
        self.assertEqual(self.client.get(self.url('detail', post.pk)).status_code, 404)
        self.assertEqual(self.client.get(self.url('photo', photo.pk)).status_code, 404)
        self.assertNotContains(self.client.get('/'), post.title)
        self.approve(post)
        self.client.force_login(self.student)
        self.assertContains(self.client.get('/'), post.title)
        self.assertContains(self.client.get(reverse('ideas:event_detail', args=[self.event.pk])), post.title)
        self.assertContains(self.client.get(self.url('detail', post.pk)), 'Переглянути відео')
        response = self.client.get(self.url('photo', photo.pk))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'image/jpeg')
        self.assertIn('no-store', response['Cache-Control'])
        self.client.logout()
        self.assertNotContains(self.client.get('/'), post.title)
        self.assertEqual(self.client.get(self.url('photo', photo.pk)).status_code, 302)
        self.client.force_login(self.unverified)
        self.assertRedirects(self.client.get(self.url('photo', photo.pk)), '/accounts/verification-pending/', fetch_redirect_response=False)
        self.assertEqual(self.client.get(self.url('')).status_code, 302)

    def test_student_and_other_member_cannot_modify(self):
        post = self.create_post()
        self.client.force_login(self.student)
        self.assertEqual(self.client.post(self.url('create'), self.payload()).status_code, 403)
        self.assertEqual(self.client.post(self.url('review', post.pk), {'action':'approve'}).status_code, 403)
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(self.url('edit', post.pk)).status_code, 403)
        self.assertEqual(self.client.post(self.url('delete', post.pk)).status_code, 403)

    def test_edit_hides_post_and_rejects_stale_review(self):
        post = self.create_post()
        self.approve(post)
        revision = post.revision
        self.client.force_login(self.member)
        self.assertEqual(self.client.post(self.url('edit', post.pk), self.payload(revision=revision)).status_code, 302)
        post.refresh_from_db()
        self.assertEqual(post.status, ParliamentPost.Status.PENDING)
        self.assertEqual(post.photos.count(), 1)
        self.client.force_login(self.secretary)
        self.client.post(self.url('review', post.pk), {'action':'approve','revision':revision,'checked':'on'})
        post.refresh_from_db()
        self.assertEqual(post.status, ParliamentPost.Status.PENDING)
        self.approve(post)

    def test_invalid_upload_and_https(self):
        self.client.force_login(self.member)
        data = self.payload(photo_1=SimpleUploadedFile('fake.jpg', b'<svg onload="alert(1)"/>', content_type='image/jpeg'))
        self.assertContains(self.client.post(self.url('create'), data), 'Не вдалося прочитати')
        data = self.payload()
        data['video_url'] = 'http://example.org'
        self.assertContains(self.client.post(self.url('create'), data), 'HTTPS')
        self.assertFalse(ParliamentPost.objects.exists())

    def test_self_approval_and_unpublish(self):
        post = self.create_post()
        self.member.additional_roles = [User.Role.MODERATOR]
        self.member.save()
        self.client.force_login(self.member)
        self.assertEqual(self.client.post(self.url('review', post.pk), {'action':'approve','revision':post.revision,'checked':'on'}).status_code, 403)
        self.approve(post)
        self.client.post(self.url('review', post.pk), {'action':'reject','revision':post.revision,'note':'Потрібно уточнити дозвіл.'})
        post.refresh_from_db()
        self.assertEqual(post.status, ParliamentPost.Status.REJECTED)
        self.client.force_login(self.student)
        self.assertEqual(self.client.get(self.url('detail', post.pk)).status_code, 404)

    def test_delete_removes_photos(self):
        post = self.create_post()
        self.client.post(self.url('delete', post.pk), {'revision':post.revision,'confirm':'on'})
        self.assertFalse(ParliamentPost.objects.exists())
        self.assertFalse(ParliamentPhoto.objects.exists())
