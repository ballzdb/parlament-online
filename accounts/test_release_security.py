"""Release gates for the school privacy and authentication regressions."""
from datetime import timedelta
import re
from urllib.parse import urlsplit

from django.apps import apps
from django.core import mail
from django.db.models.signals import post_migrate
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import SiteSettings, PRIMARY_ADMIN_EMAIL, User
from accounts.security import consume
from appeals.models import Appeal
from ideas.models import Event, Idea, ParliamentPhoto, ParliamentPost


@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
                   ALLOWED_HOSTS=['testserver'])
class ReleaseSecurityTests(TestCase):
    def setUp(self):
        self.student = User.objects.create_user(email='audit-student@khul.ukr.education',
            password='SyntheticPassword-42!', is_active=True, email_verified_at=timezone.now(),
            display_name='Synthetic Student')
        self.member = User.objects.create_user(email='audit-member@khul.ukr.education',
            password='SyntheticPassword-42!', is_active=True, email_verified_at=timezone.now(),
            role=User.Role.MEMBER, display_name='Synthetic Member')
        self.admin = User.objects.create_superuser(email=PRIMARY_ADMIN_EMAIL,
            password='SyntheticPassword-42!', email_verified_at=timezone.now())
        self.idea = Idea.objects.create(title='Synthetic approved idea', body='Synthetic content',
            author=self.student, moderation_status=Idea.ModerationStatus.APPROVED)
        self.event = Event.objects.create(title='Synthetic future school event',
            starts_at=timezone.now()+timedelta(days=1), created_by=self.member, participating_classes='9-А')

    def test_verification_get_does_not_activate_and_owner_chooses_password(self):
        registration = Client()
        owner = Client()
        data = {'email':'audit-new@khul.ukr.education', 'password':'SyntheticPassword-42!',
                'display_name':'Unconfirmed Name', 'school_class':'9-А'}
        registration.post(reverse('accounts:register'), data)
        self.assertEqual(len(mail.outbox), 1)
        url = urlsplit(re.search(r'https?://[^\s]+', mail.outbox[0].body).group()).path
        self.assertEqual(owner.get(url).status_code, 200)
        user = User.objects.get(email=data['email'])
        self.assertIsNone(user.email_verified_at)
        self.assertEqual(Client(enforce_csrf_checks=True).post(url, {}).status_code, 403)
        owner.post(url, {'display_name':'Real Student', 'school_class':'10-Б',
                        'new_password':'OwnerSpecific-837!','new_password_confirm':'OwnerSpecific-837!'})
        user.refresh_from_db()
        self.assertIsNotNone(user.email_verified_at)
        self.assertFalse(user.check_password(data['password']))
        self.assertTrue(user.check_password('OwnerSpecific-837!'))
        self.assertEqual((user.display_name, user.grade, user.class_letter), ('Real Student',10,'Б'))
        self.assertRedirects(owner.get(url), reverse('accounts:login'))

    def test_re_registration_does_not_replace_existing_pending_password_or_identity(self):
        data={'email':'pending@khul.ukr.education','password':'SyntheticPassword-42!',
              'display_name':'Initial Name','school_class':'9-А'}
        self.client.post(reverse('accounts:register'),data)
        Client().post(reverse('accounts:register'),dict(data,password='DifferentPassword-73!',display_name='Other Name'))
        user=User.objects.get(email=data['email'])
        self.assertEqual(user.display_name,'Initial Name')
        self.assertTrue(user.check_password(data['password']))
        self.assertEqual(len(mail.outbox),1)

    def test_admin_requires_verified_primary_console_account_and_shared_login(self):
        self.admin.email_verified_at=None
        self.admin.save(update_fields=['email_verified_at'])
        c=Client()
        self.assertEqual(c.post('/admin/login/?next=/admin/',
              {'username':self.admin.email,'password':'SyntheticPassword-42!'}).status_code,302)
        self.assertNotEqual(c.get('/admin/').status_code,200)
        self.assertRedirects(c.post('/accounts/login/',{'username':self.admin.email,'password':'SyntheticPassword-42!','next':'/admin/'}),
                             reverse('accounts:verification_pending'), fetch_redirect_response=False)
        self.admin.email_verified_at=timezone.now()
        self.admin.save(update_fields=['email_verified_at'])
        self.assertRedirects(c.post('/accounts/login/', {'username':self.admin.email,'password':'SyntheticPassword-42!','next':'/admin/'}),'/admin/')
        self.assertEqual(c.get('/admin/').status_code,200)
        self.admin.is_superuser=False
        self.admin.save(update_fields=['is_superuser'])
        self.assertEqual(c.get(reverse('accounts:role_management')).status_code,403)

    def test_rate_limit_is_shared_across_clients_and_account_not_only_ip(self):
        for i in range(5):
            response=Client().post(reverse('accounts:login'),{'username':self.student.email,'password':'WrongPass!'},
                                  REMOTE_ADDR=f'192.0.2.{i+1}')
            self.assertEqual(response.status_code,200)
        response=Client().post(reverse('accounts:login'),{'username':self.student.email,'password':'SyntheticPassword-42!'},
                               REMOTE_ADDR='192.0.2.40')
        self.assertEqual(response.status_code,200)
        self.assertTrue(consume('independent-test','same',1,60))
        self.assertFalse(consume('independent-test','same',1,60))

    def test_restricted_member_cannot_delete_or_change_ideas(self):
        self.member.restricted_until=timezone.now()+timedelta(days=1)
        self.member.save(update_fields=['restricted_until'])
        self.client.force_login(self.member)
        self.assertEqual(self.client.post(reverse('ideas:delete',args=[self.idea.pk])).status_code,403)
        self.assertEqual(self.client.post(reverse('ideas:detail',args=[self.idea.pk]),{'status':Idea.Status.DONE}).status_code,403)
        self.idea.refresh_from_db()
        self.assertNotEqual(self.idea.status,Idea.Status.DONE)

    def test_self_assigned_roles_and_site_settings_survive_migrate(self):
        self.client.force_login(self.admin)
        self.client.post(reverse('accounts:role_management'),{'user_id':self.admin.pk,'roles':[User.Role.STUDENT,User.Role.MODERATOR]})
        setting=SiteSettings.objects.get(key='instagram_url')
        setting.value='https://www.instagram.com/example'
        setting.save(update_fields=['value'])
        post_migrate.send(sender=apps.get_app_config('accounts'),app_config=apps.get_app_config('accounts'),using='default')
        self.admin.refresh_from_db()
        setting.refresh_from_db()
        self.assertEqual(self.admin.role,User.Role.STUDENT)
        self.assertEqual(self.admin.additional_roles,[User.Role.MODERATOR])
        self.assertTrue(self.admin.is_superuser)
        self.assertEqual(setting.value,'https://www.instagram.com/example')

    def test_public_appeals_require_explicit_review_and_private_cannot_be_published(self):
        self.client.force_login(self.student)
        self.client.post(reverse('appeals:create'),{'kind':Appeal.Kind.REVIEW,'subject':'Audit public marker','body':'Unreviewed synthetic info','visibility':Appeal.Visibility.PUBLIC})
        appeal=Appeal.objects.get(subject='Audit public marker')
        guest=Client()
        self.assertNotContains(guest.get('/'), appeal.subject)
        self.assertNotContains(guest.get(reverse('appeals:list')),appeal.subject)
        self.assertContains(self.client.get(reverse('appeals:list')),appeal.subject)
        self.client.force_login(self.admin)
        self.client.post(reverse('appeals:manage',args=[appeal.pk]),{'status':Appeal.Status.NEW,'public_approved':'on'})
        self.assertContains(guest.get('/'),appeal.subject)
        appeal.visibility=Appeal.Visibility.PRIVATE
        appeal.save(update_fields=['visibility'])
        self.client.post(reverse('appeals:manage',args=[appeal.pk]),{'status':Appeal.Status.NEW,'public_approved':'on'})
        self.assertNotContains(guest.get('/'),appeal.subject)

    def test_school_schedule_hidden_from_guests_but_available_for_verified_student(self):
        guest=Client()
        self.assertNotContains(guest.get('/'),self.event.title)
        self.assertEqual(guest.get(reverse('ideas:events')).status_code,302)
        self.assertEqual(guest.get(reverse('ideas:event_detail',args=[self.event.pk])).status_code,302)
        self.client.force_login(self.student)
        self.assertContains(self.client.get('/'),self.event.title)
        self.assertContains(self.client.get(reverse('ideas:event_detail',args=[self.event.pk])),self.event.participating_classes)

    def test_security_headers_and_oversized_upload_rejected(self):
        response=self.client.get('/')
        self.assertIn("script-src 'self'",response['Content-Security-Policy'])
        self.assertIn('camera=()',response['Permissions-Policy'])
        response=self.client.post('/ideas/feed/create/', {}, CONTENT_LENGTH=str(14*1024*1024))
        self.assertEqual(response.status_code,413)

    def test_student_cannot_assign_roles_or_see_pending_photo(self):
        post=ParliamentPost.objects.create(title='Pending',body='Synthetic',author=self.member,event=self.event)
        photo=ParliamentPhoto.objects.create(post=post,data=b'test',width=1,height=1)
        self.client.force_login(self.student)
        self.assertEqual(self.client.post(reverse('accounts:role_management'),{'user_id':self.student.pk,'role':User.Role.SECRETARY}).status_code,403)
        self.assertEqual(self.client.get(reverse('ideas:feed_photo',args=[photo.pk])).status_code,404)


from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest import skipUnless
from django.db import close_old_connections, connection, connections
from django.test import TransactionTestCase


@skipUnless(connection.vendor == 'postgresql', 'Requires PostgreSQL row locking')
class ConcurrentThrottleTests(TransactionTestCase):
    def test_simultaneous_login_attempts_cannot_exceed_limit(self):
        barrier = Barrier(12)

        def worker(_):
            close_old_connections()
            try:
                barrier.wait(timeout=15)
                return consume('concurrent-auth-test', 'synthetic-account', 5, 900)
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=12) as executor:
            self.assertEqual(sum(executor.map(worker, range(12))), 5)
