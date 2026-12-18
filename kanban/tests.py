from django.utils import timezone
from django.test import TestCase

from accounts.models import Commission, User
from kanban.models import KanbanCard, TaskActivity, TaskComment


class KanbanAccessTests(TestCase):
    def setUp(self):
        self.commission, _ = Commission.objects.get_or_create(slug='navchannia', defaults={'name': 'Навчання'})
        self.card = KanbanCard.objects.create(
            commission=self.commission,
            title='Підготувати опитування',
            description='Опис',
            status='todo',
        )

    def test_student_cannot_view_parliament_task_board(self):
        student = User.objects.create_user(email_verified_at=timezone.now(), email='student@example.com', password='Password123', role=User.Role.STUDENT, is_active=True)
        self.client.force_login(student)
        self.assertEqual(self.client.get('/kanban/navchannia/').status_code, 403)
        self.assertEqual(self.client.get(f'/kanban/card/{self.card.pk}/').status_code, 403)

    def test_member_can_view_board_with_unassigned_task(self):
        member = User.objects.create_user(email_verified_at=timezone.now(), email='member@example.com', password='Password123', role=User.Role.MEMBER, is_active=True)
        self.client.force_login(member)
        response = self.client.get(f'/kanban/{self.commission.slug}/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Підготувати опитування')
        self.assertContains(response, 'Не призначено')

    def test_member_can_edit_card_status(self):
        member = User.objects.create_user(email_verified_at=timezone.now(), email='member@example.com', password='Password123', role=User.Role.MEMBER, is_active=True)
        self.client.force_login(member)
        response = self.client.post(
            f'/kanban/card/{self.card.pk}/edit/',
            {'title': 'Підготувати опитування', 'description': 'Опис', 'assignee': '', 'due_date': '', 'status': 'in_progress'},
        )
        self.assertEqual(response.status_code, 302)
        self.card.refresh_from_db()
        self.assertEqual(self.card.status, 'in_progress')
        activity = TaskActivity.objects.get(card=self.card, action=TaskActivity.Action.UPDATED)
        self.assertEqual(activity.actor, member)
        self.assertContains(self.client.get(f'/kanban/card/{self.card.pk}/'), 'Історія завдання')

    def test_member_can_create_task(self):
        member = User.objects.create_user(email_verified_at=timezone.now(), email='member@example.com', password='Password123', role=User.Role.MEMBER, is_active=True)
        self.client.force_login(member)
        response = self.client.post('/kanban/create/', {
            'commission': self.commission.pk,
            'title': 'Організувати зустріч',
            'description': 'Підготувати план і запросити учнів.',
            'assignee': '',
            'due_date': '',
        })
        self.assertEqual(response.status_code, 302)
        task = KanbanCard.objects.get(title='Організувати зустріч')
        self.assertEqual(task.created_by, member)
        self.assertEqual(task.commission, self.commission)
        activity = TaskActivity.objects.get(card=task, action=TaskActivity.Action.CREATED)
        self.assertEqual(activity.actor, member)

    def test_student_cannot_create_task_or_comment(self):
        student = User.objects.create_user(email_verified_at=timezone.now(), email='student@example.com', password='Password123', role=User.Role.STUDENT, is_active=True)
        self.client.force_login(student)
        self.assertEqual(self.client.get('/kanban/create/').status_code, 403)
        response = self.client.post(f'/kanban/card/{self.card.pk}/', {'body': 'Оновлення'})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(TaskComment.objects.count(), 0)

    def test_member_can_comment_on_task(self):
        member = User.objects.create_user(email_verified_at=timezone.now(), email='member@example.com', password='Password123', role=User.Role.MEMBER, is_active=True)
        self.client.force_login(member)
        response = self.client.post(f'/kanban/card/{self.card.pk}/', {'body': 'Почали готувати матеріали.'})
        self.assertEqual(response.status_code, 302)
        comment = TaskComment.objects.get(card=self.card)
        self.assertEqual(comment.author, member)
        self.assertEqual(comment.body, 'Почали готувати матеріали.')
        activity = TaskActivity.objects.get(card=self.card, action=TaskActivity.Action.COMMENTED)
        self.assertEqual(activity.actor, member)
