from django.utils import timezone
from django.test import TestCase

from accounts.models import User

from .models import Appeal


class AppealSubmissionTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email_verified_at=timezone.now(),
            email='student@khul.ukr.education',
            password='Password123!',
            display_name='Учениця Тестова',
            is_active=True,
        )

    def test_signed_in_student_can_submit_public_appeal_anonymously(self):
        self.client.force_login(self.user)
        response = self.client.post(
            '/appeals/create/',
            {
                'kind': Appeal.Kind.PROPOSAL,
                'subject': 'Потрібен тихий простір',
                'body': 'Прошу облаштувати місце для навчання.',
                'visibility': Appeal.Visibility.PUBLIC,
            },
        )

        self.assertRedirects(response, '/appeals/')
        appeal = Appeal.objects.get(subject='Потрібен тихий простір')
        self.assertEqual(appeal.author, self.user)
        self.assertEqual(appeal.status, Appeal.Status.NEW)

        self.client.logout()
        self.assertNotContains(self.client.get('/appeals/'), appeal.subject)
        secretary = User.objects.create_user(email='reviewer@khul.ukr.education', password='TestPass123!', is_active=True, email_verified_at=timezone.now(), role=User.Role.SECRETARY)
        self.client.force_login(secretary)
        self.client.post(f'/appeals/{appeal.pk}/manage/', {'status': Appeal.Status.NEW, 'public_approved': 'on'})
        self.client.logout()
        response = self.client.get('/appeals/')
        self.assertContains(response, appeal.subject)
        self.assertContains(response, 'Авторство приховане')
        self.assertNotContains(response, self.user.email)
        self.assertNotContains(response, self.user.display_name)

    def test_submission_requires_login(self):
        response = self.client.get('/appeals/create/')
        self.assertRedirects(response, '/accounts/login/?next=/appeals/create/')

    def test_student_sees_public_appeals_and_own_private_appeals(self):
        other_user = User.objects.create_user(
            email_verified_at=timezone.now(),
            email='other@khul.ukr.education',
            password='Password123!',
            is_active=True,
        )
        public_appeal = Appeal.objects.create(author=other_user, subject='Публічне', body='Видиме', visibility=Appeal.Visibility.PUBLIC, public_approved=True)
        own_private_appeal = Appeal.objects.create(
            author=self.user,
            subject='Приватне моє',
            body='Тільки для мене',
            visibility=Appeal.Visibility.PRIVATE,
        )
        Appeal.objects.create(
            author=other_user,
            subject='Приватне чуже',
            body='Не показувати',
            visibility=Appeal.Visibility.PRIVATE,
        )
        self.client.force_login(self.user)

        response = self.client.get('/appeals/')

        self.assertContains(response, public_appeal.subject)
        self.assertContains(response, own_private_appeal.subject)
        self.assertNotContains(response, 'Приватне чуже')

    def test_secretary_can_see_author_of_anonymous_submission(self):
        appeal = Appeal.objects.create(author=self.user, subject='Анонімне звернення', body='Текст')
        secretary = User.objects.create_user(
            email_verified_at=timezone.now(),
            email='secretary@khul.ukr.education',
            password='Password123!',
            is_active=True,
            role=User.Role.SECRETARY,
        )
        self.client.force_login(secretary)

        response = self.client.get('/appeals/')

        self.assertContains(response, appeal.subject)
        self.assertContains(response, self.user.email)


from accounts.models import AuditLog
from ideas.models import Idea


class ModerationAppealTests(TestCase):
    def setUp(self):
        self.student = User.objects.create_user(
            email_verified_at=timezone.now(),
            email='appeal-author@khul.ukr.education',
            password='Password123',
            display_name='Автор ідеї',
            is_active=True,
        )
        self.other_student = User.objects.create_user(
            email_verified_at=timezone.now(),
            email='other-student@khul.ukr.education',
            password='Password123',
            display_name='Інший учень',
            is_active=True,
        )
        self.secretary = User.objects.create_user(
            email_verified_at=timezone.now(),
            email='appeal-secretary@khul.ukr.education',
            password='Password123',
            display_name='Секретар',
            role=User.Role.SECRETARY,
            is_active=True,
        )
        self.member = User.objects.create_user(
            email_verified_at=timezone.now(),
            email='appeal-member@khul.ukr.education',
            password='Password123',
            role=User.Role.MEMBER,
            is_active=True,
        )
        self.idea = Idea.objects.create(
            title='Відхилена ініціатива',
            body='Опис ініціативи',
            author=self.student,
            moderation_status=Idea.ModerationStatus.REJECTED,
            moderation_reason='Потрібно надати більше деталей.',
        )

    def test_author_can_submit_private_appeal_for_own_rejected_idea(self):
        self.client.force_login(self.student)
        response = self.client.post(
            f'/appeals/create/?idea={self.idea.pk}',
            {
                'related_idea_id': self.idea.pk,
                'kind': Appeal.Kind.MODERATION,
                'subject': 'Прошу переглянути рішення',
                'body': 'Додаю пояснення до своєї пропозиції.',
                'visibility': Appeal.Visibility.PUBLIC,
            },
        )
        self.assertEqual(response.status_code, 302)
        appeal = Appeal.objects.get(author=self.student)
        self.assertEqual(appeal.kind, Appeal.Kind.MODERATION)
        self.assertEqual(appeal.visibility, Appeal.Visibility.PRIVATE)
        self.assertEqual(appeal.related_idea, self.idea)

        self.client.force_login(self.other_student)
        self.assertNotContains(self.client.get('/appeals/'), 'Прошу переглянути рішення')
        self.client.force_login(self.student)
        self.assertContains(self.client.get('/appeals/'), 'Прошу переглянути рішення')
        self.client.force_login(self.secretary)
        self.assertContains(self.client.get('/appeals/'), 'Прошу переглянути рішення')

    def test_student_cannot_appeal_another_students_idea(self):
        self.client.force_login(self.other_student)
        self.assertEqual(self.client.get(f'/appeals/create/?idea={self.idea.pk}').status_code, 404)
        response = self.client.post(
            f'/appeals/create/?idea={self.idea.pk}',
            {
                'related_idea_id': self.idea.pk,
                'kind': Appeal.Kind.MODERATION,
                'subject': 'Тест',
                'body': 'Тестове звернення',
            },
        )
        self.assertEqual(response.status_code, 404)

    def test_moderation_appeal_kind_cannot_be_used_without_rejected_idea(self):
        self.client.force_login(self.student)
        response = self.client.post('/appeals/create/', {
            'kind': Appeal.Kind.MODERATION,
            'subject': 'Оскарження',
            'body': 'Спроба створити звернення без прив’язки.',
            'visibility': Appeal.Visibility.PRIVATE,
        })
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Appeal.objects.exists())

    def test_only_secretary_can_manage_and_reply_to_appeal(self):
        appeal = Appeal.objects.create(
            author=self.student,
            related_idea=self.idea,
            kind=Appeal.Kind.MODERATION,
            subject='Переглянути рішення',
            body='Прошу переглянути рішення.',
            visibility=Appeal.Visibility.PRIVATE,
        )
        self.client.force_login(self.member)
        self.assertEqual(self.client.get(f'/appeals/{appeal.pk}/manage/').status_code, 403)

        self.client.force_login(self.secretary)
        response = self.client.post(f'/appeals/{appeal.pk}/manage/', {
            'status': Appeal.Status.RESOLVED,
            'public_answer': 'Рішення переглянуто. Дякуємо за уточнення.',
        })
        self.assertEqual(response.status_code, 302)
        appeal.refresh_from_db()
        self.assertEqual(appeal.status, Appeal.Status.RESOLVED)
        self.assertEqual(appeal.public_answer, 'Рішення переглянуто. Дякуємо за уточнення.')
        self.assertTrue(AuditLog.objects.filter(action='appeal_updated', user=self.secretary).exists())

        self.client.force_login(self.student)
        self.assertContains(self.client.get('/appeals/'), 'Рішення переглянуто. Дякуємо за уточнення.')

    def test_rejected_idea_detail_offers_appeal_link_to_its_author(self):
        self.client.force_login(self.student)
        response = self.client.get(f'/ideas/{self.idea.pk}/')
        self.assertContains(response, 'Оскаржити рішення')
        self.client.force_login(self.other_student)
        self.assertEqual(self.client.get(f'/ideas/{self.idea.pk}/').status_code, 404)


class AppealPrivacyRegressionTests(TestCase):
    def setUp(self):
        self.author = User.objects.create_user(
            email_verified_at=timezone.now(),
            email='privacy-author@khul.ukr.education',
            password='Password123!',
            display_name='Автор приватного звернення',
            is_active=True,
        )
        self.other = User.objects.create_user(
            email_verified_at=timezone.now(),
            email='privacy-other@khul.ukr.education',
            password='Password123!',
            is_active=True,
            role=User.Role.MEMBER,
        )
        self.secretary = User.objects.create_user(
            email_verified_at=timezone.now(),
            email='privacy-secretary@khul.ukr.education',
            password='Password123!',
            is_active=True,
            role=User.Role.SECRETARY,
        )
        self.private = Appeal.objects.create(
            author=self.author,
            subject='Скарга з приватними деталями',
            body='Цей текст не повинен бути публічним.',
            visibility=Appeal.Visibility.PRIVATE,
        )
        self.public = Appeal.objects.create(
            author=self.author,
            subject='Відкритий відгук',
            body='Цей текст можна показувати.',
            visibility=Appeal.Visibility.PUBLIC, public_approved=True,
        )

    def test_private_appeal_is_hidden_from_anonymous_and_other_students(self):
        for user in (None, self.other):
            if user is None:
                self.client.logout()
            else:
                self.client.force_login(user)
            response = self.client.get('/appeals/')
            self.assertContains(response, self.public.subject)
            self.assertNotContains(response, self.private.subject)
            self.assertNotContains(response, self.private.body)

    def test_only_secretary_can_see_private_appeals_and_author_identity(self):
        self.client.force_login(self.other)
        response = self.client.get('/appeals/')
        self.assertNotContains(response, self.private.subject)
        self.assertContains(response, 'Авторство приховане')
        self.assertNotContains(response, self.author.email)

        self.client.force_login(self.secretary)
        response = self.client.get('/appeals/')
        self.assertContains(response, self.private.subject)
        self.assertContains(response, self.author.email)

    def test_homepage_only_displays_public_appeals(self):
        response = self.client.get('/')
        self.assertContains(response, self.public.subject)
        self.assertNotContains(response, self.private.subject)
        self.assertNotContains(response, self.private.body)
        self.assertEqual(response.context['stats']['appeal_count'], 1)
