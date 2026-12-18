from importlib import import_module
from types import SimpleNamespace

from django.apps import apps
from django.db import connection
from django.test import TestCase
from django.utils import timezone

from accounts.models import User, PRIMARY_ADMIN_EMAIL
from ideas.models import Idea
from kanban.models import KanbanCard, TaskComment
from ideas.forms import IdeaForm
from kanban.forms import TaskCreateForm

migrate_roles = import_module('accounts.migrations.0013_remove_commissionmember_commission_and_more').migrate_legacy_roles


class UnifiedParliamentTests(TestCase):
    def make_user(self, email, **kwargs):
        return User.objects.create_user(email=email, password='SyntheticTest-429!', is_active=True,
                                        email_verified_at=timezone.now(), **kwargs)

    def test_old_roles_keep_parliament_access_without_granting_moderator(self):
        member = self.make_user('former-head@khul.ukr.education', role='commission_head', additional_roles=['student', 'member'])
        owner = self.make_user(PRIMARY_ADMIN_EMAIL, role='secretary', additional_roles=['commission_head', 'moderator'],
                               is_staff=True, is_superuser=True)
        idea = Idea.objects.create(author=member, title='Existing idea', body='Test', assigned_moderator=member)
        other = Idea.objects.create(author=member, title='Another idea', body='Test', assigned_moderator=owner)
        card = KanbanCard.objects.create(title='Existing task', created_by=member, assignee=member)
        comment = TaskComment.objects.create(card=card, author=member, body='Existing comment')
        migrate_roles(apps, SimpleNamespace(connection=connection))
        member.refresh_from_db()
        owner.refresh_from_db()
        idea.refresh_from_db()
        other.refresh_from_db()
        self.assertEqual((member.role, member.additional_roles), ('member', ['student']))
        self.assertEqual(owner.additional_roles, ['member', 'moderator'])
        self.assertTrue(owner.is_staff and owner.is_superuser)
        self.assertIsNone(idea.assigned_moderator)
        self.assertEqual(other.assigned_moderator, owner)
        self.assertTrue(TaskComment.objects.filter(pk=comment.pk, card=card).exists())
        self.client.force_login(member)
        self.assertEqual(self.client.get('/kanban/').status_code, 200)
        self.assertEqual(self.client.get('/moderation/').status_code, 403)

    def test_forms_and_pages_have_no_group_selector(self):
        member = self.make_user('member-clean@khul.ukr.education', role=User.Role.MEMBER)
        self.client.force_login(member)
        self.assertEqual(list(IdeaForm().fields), ['title', 'body'])
        self.assertNotIn('commission', TaskCreateForm().fields)
        card = KanbanCard.objects.create(title='Combined task', created_by=member)
        self.assertContains(self.client.get('/kanban/'), card.title)
        self.assertNotContains(self.client.get('/kanban/'), 'Комісія')
        self.assertNotContains(self.client.get('/ideas/create/'), 'Комісія')
        self.assertNotContains(self.client.get('/kanban/create/'), 'Комісія')
        self.assertRedirects(self.client.get('/kanban/navchannia/'), '/kanban/')
        self.assertNotIn('commission_head', User.Role.values)
