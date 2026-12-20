from datetime import timedelta

from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import AuditLog, PRIMARY_ADMIN_EMAIL, User
from .models import Event, Idea


class StandaloneEventTests(TestCase):
    def setUp(self):
        self.member = User.objects.create_user(email_verified_at=timezone.now(), email='event-member@khul.ukr.education',
            password='TestPass123!', is_active=True, role=User.Role.MEMBER)
        self.student = User.objects.create_user(email_verified_at=timezone.now(), email='event-student@khul.ukr.education',
            password='TestPass123!', is_active=True)
        self.admin = User.objects.create_user(email_verified_at=timezone.now(), is_staff=True, is_superuser=True, email=PRIMARY_ADMIN_EMAIL,
            password='TestPass123!', is_active=True)
        self.url = reverse('ideas:event_create_standalone')
        self.payload = {
            'title': 'Самостійний захід',
            'description': 'Опис заходу',
            'starts_at': timezone.localtime(timezone.now()+timedelta(days=2)).strftime('%Y-%m-%dT%H:%M'),
            'organiser': 'Учнівський парламент',
            'participating_classes': '10-А',
            'reference_url': 'https://example.org/details',
            'image_url': '',
        }

    def test_member_creates_without_idea(self):
        self.client.force_login(self.member)
        self.assertContains(self.client.get(reverse('ideas:events')), self.url)
        self.assertContains(self.client.get(reverse('home')), self.url)
        self.assertContains(self.client.get(self.url), 'Створити подію')
        response = self.client.post(self.url, self.payload)
        event = Event.objects.get()
        self.assertIsNone(event.source_idea_id)
        self.assertEqual(event.created_by, self.member)
        self.assertEqual(event.title, self.payload['title'])
        self.assertRedirects(response, reverse('ideas:event_detail', args=[event.pk]))
        self.assertContains(self.client.get(reverse('ideas:events')), event.title)
        self.assertContains(self.client.get(reverse('home')), event.title)
        self.assertTrue(AuditLog.objects.filter(action='event_created', user=self.member).exists())

    def test_member_creates_past_event_in_archive_and_home(self):
        self.client.force_login(self.member)
        past_date = timezone.localtime(timezone.now() - timedelta(days=30)).replace(second=0, microsecond=0)
        payload = dict(self.payload, starts_at=past_date.strftime('%Y-%m-%dT%H:%M'),
                       title='Проведений захід', outcome='Звіт про захід', participant_count=15)
        response = self.client.post(self.url, payload)
        event = Event.objects.get()
        self.assertRedirects(response, reverse('ideas:event_detail', args=[event.pk]))
        self.assertEqual(event.starts_at, past_date)
        self.assertEqual(event.outcome, payload['outcome'])
        self.assertEqual(event.participant_count, 15)
        self.assertTrue(AuditLog.objects.filter(action='event_created', user=self.member).exists())
        archive = self.client.get(reverse('ideas:events'))
        self.assertIn(event, list(archive.context['past_events']))
        self.assertNotIn(event, list(archive.context['upcoming_events']))
        self.assertContains(archive, event.title)
        home = self.client.get(reverse('home'))
        self.assertIn(event, list(home.context['recent_events']))
        self.assertNotIn(event, list(home.context['events']))
        self.assertContains(home, event.title)
        self.assertContains(self.client.get(reverse('ideas:event_detail', args=[event.pk])), 'Додати фото')

    def test_member_creates_past_event_from_approved_idea(self):
        self.client.force_login(self.member)
        idea = Idea.objects.create(title='Ідея', body='Опис', author=self.student,
                                   moderation_status=Idea.ModerationStatus.APPROVED)
        past_date = timezone.localtime(timezone.now() - timedelta(days=1)).strftime('%Y-%m-%dT%H:%M')
        response = self.client.post(reverse('ideas:event_create', args=[idea.pk]),
                                    dict(self.payload, starts_at=past_date))
        event = Event.objects.get()
        self.assertEqual(event.source_idea, idea)
        self.assertLess(event.starts_at, timezone.now())
        self.assertRedirects(response, reverse('ideas:detail', args=[idea.pk]))
        self.assertIn(event, list(self.client.get(reverse('ideas:events')).context['past_events']))

    def test_primary_admin_can_create_without_parliament_role(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.client.post(self.url, self.payload).status_code, 302)
        self.assertEqual(Event.objects.get().created_by, self.admin)

    def test_anonymous_and_student_cannot_create(self):
        self.assertEqual(self.client.get(reverse('ideas:events')).status_code, 302)
        self.assertEqual(self.client.get(self.url).status_code, 302)
        self.client.force_login(self.student)
        self.assertNotContains(self.client.get(reverse('ideas:events')), self.url)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(self.client.post(self.url, self.payload).status_code, 403)
        self.assertFalse(Event.objects.exists())

    def test_restricted_member_cannot_create(self):
        self.member.restricted_until = timezone.now()+timedelta(days=1)
        self.member.save(update_fields=['restricted_until'])
        self.client.force_login(self.member)
        self.assertEqual(self.client.post(self.url, self.payload).status_code, 403)
        self.assertFalse(Event.objects.exists())

    def test_invalid_form_and_csrf(self):
        self.client.force_login(self.member)
        for invalid_date in ('', 'not-a-date', '2026-02-30T12:00'):
            self.assertContains(self.client.post(self.url, dict(self.payload, starts_at=invalid_date)), 'errorlist')
        self.assertContains(self.client.post(self.url, dict(self.payload, title='')), 'errorlist')
        self.assertFalse(Event.objects.exists())
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.member)
        self.assertEqual(client.post(self.url, self.payload).status_code, 403)
        self.assertFalse(Event.objects.exists())

    def test_existing_idea_workflow_unchanged(self):
        self.client.force_login(self.member)
        idea = Idea.objects.create(title='Ідея', body='Опис', author=self.student)
        url = reverse('ideas:event_create', args=[idea.pk])
        self.assertEqual(self.client.get(url).status_code, 404)
        idea.moderation_status = Idea.ModerationStatus.APPROVED
        idea.save(update_fields=['moderation_status'])
        self.assertContains(self.client.get(url), 'Створити подію на основі ідеї')
        response = self.client.post(url, self.payload)
        self.assertEqual(Event.objects.get().source_idea, idea)
        self.assertRedirects(response, reverse('ideas:detail', args=[idea.pk]))
