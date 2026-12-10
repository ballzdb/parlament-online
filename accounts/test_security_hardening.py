from django.test import TestCase
from django.utils import timezone

from accounts.forms import RegistrationForm
from accounts.models import PRIMARY_ADMIN_EMAIL, User
from analytics.models import PageView


class SecurityHardeningTests(TestCase):
    def setUp(self):
        self.student = User.objects.create_user(
            email='hardening-student@khul.ukr.education',
            password='Cobalt!Ridge27_Test', is_active=True,
            email_verified_at=timezone.now(),
        )
        self.secretary = User.objects.create_user(
            email='hardening-secretary@khul.ukr.education',
            password='Cobalt!Ridge27_Test', is_active=True,
            role=User.Role.SECRETARY, email_verified_at=timezone.now(),
        )

    def test_weak_password_is_rejected(self):
        form = RegistrationForm({
            'email': 'new-student@khul.ukr.education',
            'password': 'password123', 'display_name': 'Test',
            'school_class': '9-А',
        })
        self.assertFalse(form.is_valid())
        self.assertIn('password', form.errors)

    def test_secretary_cannot_reset_privileged_account(self):
        admin = User.objects.create_superuser(
            email=PRIMARY_ADMIN_EMAIL, password='Cobalt!Ridge27_Test',
        )
        self.client.force_login(self.secretary)
        self.client.post('/accounts/reset/', {'email': admin.email})
        admin.refresh_from_db()
        self.assertTrue(admin.check_password('Cobalt!Ridge27_Test'))
        self.assertFalse(admin.must_change_password)

    def test_temporary_password_blocks_other_pages(self):
        self.student.must_change_password = True
        self.student.save(update_fields=['must_change_password'])
        self.client.force_login(self.student)
        self.assertRedirects(self.client.get('/ideas/'), '/accounts/profile/', fetch_redirect_response=False)

    def test_invalid_verification_does_not_expose_pending_account(self):
        self.student.email_verified_at = None
        self.student.save(update_fields=['email_verified_at'])
        self.client.get(f'/accounts/verify/{self.student.pk}/invalid-token/')
        self.assertNotIn('pending_email_verification_user_id', self.client.session)
        self.assertFalse(PageView.objects.filter(path__contains='invalid-token').exists())

    def test_sensitive_account_urls_not_recorded(self):
        self.client.force_login(self.student)
        self.client.get('/accounts/profile/')
        self.assertFalse(PageView.objects.exists())

    def test_authenticated_pages_are_not_publicly_cached(self):
        self.client.force_login(self.student)
        response = self.client.get('/accounts/profile/')
        self.assertIn('no-store', response.headers['Cache-Control'])
