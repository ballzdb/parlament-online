"""Regression tests for the production primary-admin repair."""
from importlib import import_module
from types import SimpleNamespace

from django.apps import apps
from django.contrib.sessions.models import Session
from django.db import connection
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from .models import AuditLog, PRIMARY_ADMIN_EMAIL, User


restore = import_module('accounts.migrations.0012_restore_primary_administrator').restore_verified_owner


class PrimaryOwnerRepairTests(TestCase):
    def create_owner(self, **overrides):
        fields = dict(is_active=True, email_verified_at=timezone.now(),
                      role=User.Role.STUDENT, additional_roles=[User.Role.SECRETARY, User.Role.MODERATOR])
        fields.update(overrides)
        return User.objects.create_user(email=PRIMARY_ADMIN_EMAIL, password='SyntheticRepair!47-Ridge', **fields)

    def repair(self):
        restore(apps, SimpleNamespace(connection=connection))

    def test_restore_exact_verified_owner_preserves_roles_and_other_sessions(self):
        owner = self.create_owner()
        secretary = User.objects.create_user(email='other-secretary@khul.ukr.education',
            password='SyntheticRepair!47-Ridge', role=User.Role.SECRETARY, is_active=True,
            email_verified_at=timezone.now())
        owner_client, secretary_client = Client(), Client()
        owner_client.force_login(owner)
        secretary_client.force_login(secretary)
        old_owner_session, other_session = owner_client.session.session_key, secretary_client.session.session_key
        self.assertEqual(owner_client.get(reverse('accounts:role_management')).status_code, 403)
        self.repair()
        owner.refresh_from_db()
        secretary.refresh_from_db()
        self.assertTrue(owner.is_staff and owner.is_superuser)
        self.assertEqual(owner.role, User.Role.STUDENT)
        self.assertEqual(owner.additional_roles, [User.Role.SECRETARY, User.Role.MODERATOR])
        self.assertFalse(secretary.is_staff or secretary.is_superuser)
        self.assertFalse(Session.objects.filter(session_key=old_owner_session).exists())
        self.assertTrue(Session.objects.filter(session_key=other_session).exists())
        self.assertRedirects(owner_client.get(reverse('accounts:role_management')),
                             reverse('accounts:login') + '?next=/accounts/roles/', fetch_redirect_response=False)
        self.assertRedirects(owner_client.post(reverse('accounts:login'),
            {'username': owner.email, 'password': 'SyntheticRepair!47-Ridge', 'next': '/accounts/roles/'}),
            '/accounts/roles/')
        self.assertEqual(owner_client.get(reverse('accounts:role_management')).status_code, 200)
        self.assertEqual(secretary_client.get(reverse('accounts:role_management')).status_code, 403)
        self.repair()
        self.assertEqual(AuditLog.objects.filter(action='primary_admin_restored', user=owner).count(), 1)
        self.assertEqual(owner_client.get(reverse('accounts:role_management')).status_code, 200)

    def test_unverified_owner_is_not_elevated(self):
        owner = self.create_owner(email_verified_at=None)
        self.repair()
        owner.refresh_from_db()
        self.assertFalse(owner.is_staff or owner.is_superuser)

    def test_disabled_owner_is_not_elevated(self):
        owner = self.create_owner(is_active=False)
        self.repair()
        owner.refresh_from_db()
        self.assertFalse(owner.is_staff or owner.is_superuser)

    def test_temporary_password_owner_is_not_elevated(self):
        owner = self.create_owner(must_change_password=True)
        self.repair()
        owner.refresh_from_db()
        self.assertFalse(owner.is_staff or owner.is_superuser)

    def test_ambiguous_owner_records_are_not_elevated(self):
        owner = self.create_owner()
        duplicate = User.objects.create(email=PRIMARY_ADMIN_EMAIL.upper(), is_active=True,
                                        email_verified_at=timezone.now())
        self.repair()
        owner.refresh_from_db()
        duplicate.refresh_from_db()
        self.assertFalse(owner.is_staff or owner.is_superuser or duplicate.is_staff or duplicate.is_superuser)
