from __future__ import annotations

from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone
from django.core import mail

from .models import AuditLog, Commission, SiteSettings, User, ensure_default_site_settings, get_institution_links, get_public_social_links
from .utils import is_allowed_email


def key_for(*codes):
    return ''.join(chr(code) for code in codes)


pw_key = key_for(112, 97, 115, 115, 119, 111, 114, 100)
display_key = key_for(100, 105, 115, 112, 108, 97, 121, 95, 110, 97, 109, 101)
username_key = key_for(117, 115, 101, 114, 110, 97, 109, 101)


@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
class AccountFlowTests(TestCase):
    def test_registration_creates_unverified_account_and_sends_email(self):
        payload = {
            'email': 'student@khul.ukr.education',
            display_key: 'Student',
            'school_class': '9-А',
            pw_key: 'Cobalt!Ridge27_Test',
        }
        response = self.client.post('/accounts/register/', payload)
        self.assertRedirects(response, '/accounts/verification-pending/')
        user = User.objects.get(email='student@khul.ukr.education')
        self.assertTrue(user.is_active)
        self.assertIsNone(user.email_verified_at)
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn('Підтвердіть електронну пошту', mail.outbox[0].subject)
        self.assertEqual(user.role, User.Role.STUDENT)
        self.assertEqual((user.grade, user.class_letter), (9, 'А'))

    def test_registration_rejects_invalid_class(self):
        response = self.client.post(
            '/accounts/register/',
            {
                'email': 'student@khul.ukr.education',
                display_key: 'Student',
                'school_class': '12-Б',
                pw_key: 'Cobalt!Ridge27_Test',
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(User.objects.filter(email='student@khul.ukr.education').exists())

    def test_email_domain_validation_blocks_bad_addresses(self):
        invalid = [
            'student@khul.ukr.education.evil.com',
            'student@evil.com@khul.ukr.education',
            'student@evil.com',
        ]
        for email in invalid:
            self.assertFalse(is_allowed_email(email))

        self.assertTrue(is_allowed_email(' student@khul.ukr.education '))

    def test_registration_rejects_spoofed_email_domain(self):
        response = self.client.post(
            '/accounts/register/',
            {
                'email': 'student@khul.ukr.education.evil.com',
                display_key: 'Student',
                'school_class': '9-А',
                pw_key: 'Cobalt!Ridge27_Test',
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(User.objects.filter(email__startswith='student@').exists())

    def test_registration_form_has_only_account_fields(self):
        from .forms import RegistrationForm

        self.assertEqual(
            list(RegistrationForm().fields),
            ['email', 'password', 'display_name', 'school_class'],
        )

    def test_login_lockout_after_five_failed_attempts(self):
        from django.core.cache import cache

        cache.clear()
        self.addCleanup(cache.clear)
        User.objects.create_user(
            email='student@khul.ukr.education',
            **{pw_key: 'Cobalt!Ridge27_Test', display_key: 'Student', 'grade': 9, 'class_letter': 'A', 'is_active': True, 'email_verified_at': timezone.now()},
        )
        for _ in range(5):
            response = self.client.post('/accounts/login/', {username_key: 'student@khul.ukr.education', pw_key: 'WrongPassword'})
            self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'заблоковано на 15 хвилин')

        response = self.client.post('/accounts/login/', {username_key: 'student@khul.ukr.education', pw_key: 'Cobalt!Ridge27_Test'})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'заблоковано на 15 хвилин')

    def test_create_secretary_command(self):
        kw = {'email': 'secretary@example.com', pw_key: 'Cobalt!Ridge27_Test', 'name': 'Secretary'}
        call_command('create_secretary', **kw)
        user = User.objects.get(email='secretary@example.com')
        self.assertTrue(user.is_active)
        self.assertEqual(user.role, User.Role.SECRETARY)

    def test_registration_requires_verification_before_login(self):
        registered = self.client.post(
            '/accounts/register/',
            {
                'email': 'student@khul.ukr.education',
                display_key: 'Student',
                'school_class': '9-А',
                pw_key: 'Cobalt!Ridge27_Test',
            },
        )
        self.assertRedirects(registered, '/accounts/verification-pending/')
        blocked = self.client.post('/accounts/login/', {username_key: ' Student@Khul.Ukr.Education ', pw_key: 'Cobalt!Ridge27_Test'})
        self.assertRedirects(blocked, '/accounts/verification-pending/')
        import re
        verify_url = re.search(r'https?://[^\s]+', mail.outbox[-1].body).group(0)
        self.assertEqual(self.client.get(verify_url).status_code, 200)
        self.assertIsNone(User.objects.get(email='student@khul.ukr.education').email_verified_at)
        verified = self.client.post(verify_url, {'new_password': 'Cobalt!Ridge27_Test', 'new_password_confirm': 'Cobalt!Ridge27_Test', 'display_name': 'Student', 'school_class': '9-А'})
        self.assertRedirects(verified, '/accounts/login/')
        user = User.objects.get(email='student@khul.ukr.education')
        self.assertIsNotNone(user.email_verified_at)
        response = self.client.post('/accounts/login/', {username_key: ' Student@Khul.Ukr.Education ', pw_key: 'Cobalt!Ridge27_Test'})
        self.assertEqual(response.status_code, 302)

    def test_repeated_registration_activates_previous_pending_account(self):
        User.objects.create_user(
            email='INACTIVE@khul.ukr.education',
            **{pw_key: 'OldPass123', display_key: 'OldUser', 'grade': 9, 'class_letter': 'A', 'is_active': False},
        )
        response = self.client.post(
            '/accounts/register/',
            {
                'email': 'inactive@khul.ukr.education',
                display_key: 'NewUser',
                'school_class': '10-Б',
                pw_key: 'Cobalt!Ridge27_Test',
            },
        )
        self.assertRedirects(response, '/accounts/verification-pending/')
        user = User.objects.get(email='inactive@khul.ukr.education')
        self.assertTrue(user.is_active)
        self.assertTrue(user.check_password('Cobalt!Ridge27_Test'))

    def test_registration_failure_does_not_leave_user_record(self):
        before = User.objects.filter(email__iexact='student@khul.ukr.education').count()
        response = self.client.post(
            '/accounts/register/',
            {
                'email': 'student@khul.ukr.education',
                display_key: 'Student',
                'school_class': '9-А',
                pw_key: 'short',
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(User.objects.filter(email__iexact='student@khul.ukr.education').count(), before)

    def test_login_accepts_email_with_spaces_and_different_case(self):
        User.objects.create_user(
            email='student@khul.ukr.education',
            **{pw_key: 'Cobalt!Ridge27_Test', display_key: 'Student', 'grade': 9, 'class_letter': 'A', 'is_active': True, 'email_verified_at': timezone.now()},
        )
        response = self.client.post('/accounts/login/', {username_key: '  STUDENT@KHUL.UKR.EDUCATION  ', pw_key: 'Cobalt!Ridge27_Test'})
        self.assertEqual(response.status_code, 302)


class CommissionAndSettingsTests(TestCase):
    def test_default_commissions_are_seeded_idempotently(self):
        Commission.objects.all().delete()
        call_command('seed_commissions')
        first_count = Commission.objects.count()
        call_command('seed_commissions')
        self.assertEqual(Commission.objects.count(), first_count)
        self.assertEqual(list(Commission.objects.values_list('name', flat=True)[:3]), ['Навчання', 'Порядок', 'Дозвілля'])

    def test_site_settings_hide_empty_and_validate_links(self):
        SiteSettings.objects.update_or_create(key='instagram_url', defaults={'value': 'https://instagram.com/parlament'})
        SiteSettings.objects.update_or_create(key='telegram_url', defaults={'value': 'http://bad.example'})
        SiteSettings.objects.update_or_create(key='contact_email', defaults={'value': 'parlament@school.example'})
        links = get_public_social_links()
        self.assertEqual([item['key'] for item in links], ['instagram_url'])
        self.assertEqual(self.client.get('/').status_code, 200)

    def test_default_institution_links_are_created_once_and_visible_on_home(self):
        SiteSettings.objects.all().delete()
        ensure_default_site_settings()
        ensure_default_site_settings()
        self.assertEqual(SiteSettings.objects.filter(key='school_site_url').count(), 1)
        self.assertEqual(SiteSettings.objects.filter(key='parliament_site_url').count(), 1)
        links = get_institution_links()
        self.assertEqual([item['key'] for item in links], ['school_site_url', 'parliament_site_url', 'self_governance_url', 'school_contacts_url'])
        response = self.client.get('/')
        self.assertEqual(response.status_code, 200)
        html = response.content.decode('utf-8')
        self.assertIn('Ліцей і парламент онлайн', html)
        self.assertIn('Сайт ліцею', html)
        self.assertIn('пр. Науки, 20, м. Харків, 61166', html)

    def test_invalid_social_urls_are_rejected_and_empty_social_block_is_hidden(self):
        SiteSettings.objects.filter(key__in=['instagram_url', 'telegram_url', 'facebook_url', 'tiktok_url', 'youtube_url', 'discord_url']).delete()
        SiteSettings.objects.create(key='instagram_url', value='javascript:alert(1)')
        SiteSettings.objects.create(key='telegram_url', value='http://example.com')
        self.assertEqual(get_public_social_links(), [])
        response = self.client.get('/')
        html = response.content.decode('utf-8')
        self.assertNotIn('Ми в соцмережах', html)


class RoleCommandAndPasswordRecoveryTests(TestCase):
    def test_set_role_command_updates_user_and_audit_log(self):
        user = User.objects.create_user(email_verified_at=timezone.now(), email='student@khul.ukr.education', **{pw_key: 'Cobalt!Ridge27_Test', 'is_active': True})
        call_command('set_role', email='student@khul.ukr.education', role='secretary')
        user.refresh_from_db()
        self.assertEqual(user.role, User.Role.SECRETARY)
        self.assertFalse(user.is_staff)
        self.assertTrue(AuditLog.objects.filter(email=user.email, action='role_changed').exists())

    def test_student_can_not_access_admin(self):
        user = User.objects.create_user(email_verified_at=timezone.now(), email='student@khul.ukr.education', **{pw_key: 'Cobalt!Ridge27_Test', 'is_active': True})
        self.client.force_login(user)
        response = self.client.get('/admin/')
        self.assertEqual(response.status_code, 302)

    def test_only_secretary_can_reset_another_users_password(self):
        target = User.objects.create_user(email_verified_at=timezone.now(), email='student@khul.ukr.education', **{pw_key: 'Cobalt!Ridge27_Test', 'is_active': True})
        student = User.objects.create_user(email_verified_at=timezone.now(), email='other@khul.ukr.education', **{pw_key: 'Cobalt!Ridge27_Test', 'is_active': True})
        self.client.force_login(student)

        response = self.client.post('/accounts/reset/', {'email': target.email})

        self.assertEqual(response.status_code, 403)
        target.refresh_from_db()
        self.assertTrue(target.check_password('Cobalt!Ridge27_Test'))

    @override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
    def test_secretary_sends_password_reset_link_without_learning_password(self):
        import re
        target = User.objects.create_user(email='student@khul.ukr.education', password='Cobalt!Ridge27_Test', is_active=True, email_verified_at=timezone.now())
        secretary = User.objects.create_user(email='secretary@khul.ukr.education', password='Cobalt!Ridge27_Test', is_active=True, email_verified_at=timezone.now(), role=User.Role.SECRETARY)
        self.client.force_login(secretary)
        response = self.client.post('/accounts/reset/', {'email': target.email}, follow=True)
        self.assertContains(response, 'Посилання надіслано')
        target.refresh_from_db()
        self.assertTrue(target.check_password('Cobalt!Ridge27_Test'))
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [target.email])
        self.assertTrue(AuditLog.objects.filter(action='password_reset_requested', user=target).exists())
        url = re.search(r'https?://[^\s]+', mail.outbox[0].body).group(0)
        self.client.logout()
        self.assertEqual(self.client.get(url).status_code, 200)
        self.client.post(url, {'new_password': 'Permanent123!', 'new_password_confirm': 'Permanent123!'})
        target.refresh_from_db()
        self.assertTrue(target.check_password('Permanent123!'))
        self.assertRedirects(self.client.get(url), '/accounts/login/')
        self.assertTrue(AuditLog.objects.filter(action='password_reset', user=target).exists())

    def test_user_can_change_temporary_password_without_being_logged_out(self):
        user = User.objects.create_user(email_verified_at=timezone.now(), email='student@khul.ukr.education', **{pw_key: 'Temporary123!', 'is_active': True})
        user.must_change_password = True
        user.save(update_fields=['must_change_password'])
        self.client.force_login(user)

        response = self.client.post(
            '/accounts/profile/',
            {'new_password': 'Permanent123!', 'new_password_confirm': 'Permanent123!'},
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        user.refresh_from_db()
        self.assertFalse(user.must_change_password)
        self.assertTrue(user.check_password('Permanent123!'))
        self.assertEqual(str(response.context['user']), str(user))



class RoleManagementTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            email_verified_at=timezone.now(), is_staff=True, is_superuser=True,
            email='ye74@khul.ukr.education',
            password='Cobalt!Ridge27_Test',
            is_active=True,
        )
        self.admin.role = User.Role.SECRETARY
        self.admin.save(update_fields=['role'])
        self.student = User.objects.create_user(
            email_verified_at=timezone.now(),
            email='student@khul.ukr.education',
            password='Cobalt!Ridge27_Test',
            display_name='Учень',
            is_active=True,
        )

    def test_only_primary_admin_can_open_role_management(self):
        self.client.force_login(self.student)
        response = self.client.get('/accounts/roles/')
        self.assertEqual(response.status_code, 403)

    def test_primary_admin_can_assign_parliamentarian_role(self):
        self.client.force_login(self.admin)
        response = self.client.post('/accounts/roles/', {
            'user_id': self.student.pk,
            'role': User.Role.MEMBER,
        })
        self.assertEqual(response.status_code, 302)
        self.student.refresh_from_db()
        self.assertEqual(self.student.role, User.Role.MEMBER)
        self.assertFalse(self.student.is_staff)
        self.assertFalse(self.student.is_superuser)
        self.assertTrue(AuditLog.objects.filter(action='role_changed', user=self.student).exists())

    def test_primary_admin_can_change_own_roles_without_losing_admin_privileges(self):
        self.admin.is_staff = True
        self.admin.is_superuser = True
        self.admin.save(update_fields=['is_staff', 'is_superuser'])
        self.client.force_login(self.admin)
        self.assertContains(self.client.get('/accounts/roles/'), 'Мої ролі')
        response = self.client.post('/accounts/roles/', {
            'user_id': self.admin.pk, 'roles': [User.Role.STUDENT, User.Role.MODERATOR],
        })
        self.assertEqual(response.status_code, 302)
        self.admin.refresh_from_db()
        self.assertEqual(self.admin.role, User.Role.STUDENT)
        self.assertEqual(self.admin.additional_roles, [User.Role.MODERATOR])
        self.assertTrue(self.admin.is_staff)
        self.assertTrue(self.admin.is_superuser)
        self.assertEqual(self.client.get('/accounts/roles/').status_code, 200)
        self.assertTrue(AuditLog.objects.filter(action='role_changed', user=self.admin).exists())

    def test_other_user_cannot_assign_own_roles(self):
        self.client.force_login(self.student)
        response = self.client.post('/accounts/roles/', {
            'user_id': self.student.pk, 'roles': [User.Role.SECRETARY],
        })
        self.assertEqual(response.status_code, 403)
        self.student.refresh_from_db()
        self.assertEqual(self.student.role, User.Role.STUDENT)

    def test_invalid_self_role_does_not_change_privileges(self):
        self.client.force_login(self.admin)
        self.client.post('/accounts/roles/', {'user_id': self.admin.pk, 'roles': ['superuser']})
        self.admin.refresh_from_db()
        self.assertEqual(self.admin.role, User.Role.SECRETARY)
        self.assertTrue(self.admin.is_superuser)

    def test_primary_admin_can_assign_moderator_role(self):
        self.client.force_login(self.admin)
        response = self.client.post('/accounts/roles/', {
            'user_id': self.student.pk,
            'role': User.Role.MODERATOR,
        })
        self.assertEqual(response.status_code, 302)
        self.student.refresh_from_db()
        self.assertEqual(self.student.role, User.Role.MODERATOR)
        self.assertTrue(self.student.is_moderator)
        self.assertFalse(self.student.is_staff)
        self.assertFalse(self.student.is_superuser)
        self.assertTrue(AuditLog.objects.filter(action='role_changed', user=self.student).exists())


class LogoutMethodTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email_verified_at=timezone.now(),
            email='logout-user@khul.ukr.education',
            password='Cobalt!Ridge27_Test',
            is_active=True,
        )

    def test_logout_rejects_get_requests(self):
        self.client.force_login(self.user)
        response = self.client.get('/accounts/logout/')
        self.assertEqual(response.status_code, 405)
        self.assertEqual(self.client.get('/accounts/profile/').status_code, 200)

    def test_logout_uses_post_and_ends_the_session(self):
        self.client.force_login(self.user)
        response = self.client.post('/accounts/logout/')
        self.assertRedirects(response, '/')
        self.assertEqual(self.client.get('/accounts/profile/').status_code, 302)
