from datetime import timedelta

from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import AuditLog, PRIMARY_ADMIN_EMAIL, User
from .models import Event, Idea, ParliamentPost, ParliamentPhoto


class EventAdministrationTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(email_verified_at=timezone.now(), is_staff=True, is_superuser=True, email=PRIMARY_ADMIN_EMAIL, password='TestPass123!', is_active=True)
        self.member = User.objects.create_user(email_verified_at=timezone.now(), email='member-delete@khul.ukr.education', password='TestPass123!', is_active=True, role=User.Role.MEMBER)
        self.student = User.objects.create_user(email_verified_at=timezone.now(), email='student-delete@khul.ukr.education', password='TestPass123!', is_active=True)
        self.idea = Idea.objects.create(title='Ідея', body='Текст', author=self.student)
        self.past = Event.objects.create(title='Минула подія', starts_at=timezone.now()-timedelta(days=1), created_by=self.member, source_idea=self.idea)
        self.future = Event.objects.create(title='Майбутня подія', starts_at=timezone.now()+timedelta(days=1), created_by=self.member)
        self.post = ParliamentPost.objects.create(title='Звіт', body='Текст', author=self.member, event=self.past)
        self.photo = ParliamentPhoto.objects.create(post=self.post, data=b'test', width=1, height=1)

    def url(self, event):
        return reverse('ideas:event_delete', args=[event.pk])

    def test_admin_can_delete_past_and_future_events_even_with_student_role(self):
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(reverse('ideas:events')), self.url(self.past))
        self.assertContains(self.client.get(reverse('ideas:events')), self.url(self.future))
        self.assertContains(self.client.get(reverse('ideas:event_detail', args=[self.future.pk])), self.url(self.future))
        self.assertContains(self.client.get(self.url(self.past)), 'Видалити подію?')
        self.assertTrue(Event.objects.filter(pk=self.past.pk).exists())
        for event in (self.past, self.future):
            self.assertRedirects(self.client.post(self.url(event), {'confirm':'yes'}), reverse('ideas:events'))
        self.assertFalse(Event.objects.exists())
        self.assertTrue(Idea.objects.filter(pk=self.idea.pk).exists())
        self.post.refresh_from_db()
        self.assertIsNone(self.post.event_id)
        self.assertTrue(ParliamentPhoto.objects.filter(pk=self.photo.pk).exists())
        self.assertEqual(AuditLog.objects.filter(action='event_deleted', user=self.admin).count(), 2)

    def test_other_accounts_cannot_delete(self):
        for user in (self.student, self.member):
            self.client.force_login(user)
            self.assertNotContains(self.client.get(reverse('ideas:events')), self.url(self.past))
            self.assertEqual(self.client.get(self.url(self.past)).status_code, 403)
            self.assertEqual(self.client.post(self.url(self.past), {'confirm':'yes'}).status_code, 403)
        self.assertTrue(Event.objects.filter(pk=self.past.pk).exists())

    def test_confirmation_and_csrf_required(self):
        self.client.force_login(self.admin)
        self.client.post(self.url(self.past))
        self.assertTrue(Event.objects.filter(pk=self.past.pk).exists())
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.admin)
        self.assertEqual(client.post(self.url(self.past), {'confirm':'yes'}).status_code, 403)

    def test_admin_can_edit_after_changing_roles(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse('ideas:event_edit', args=[self.future.pk])).status_code, 200)
