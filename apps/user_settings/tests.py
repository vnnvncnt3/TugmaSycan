from django.core import mail
from django.test import RequestFactory, TestCase

from apps.job_requirements.models import JobRequirement
from apps.search_history.models import SearchHistory
from apps.users.models import User

from .models import UserSettings
from .utils import send_screening_finished_email


class ScreeningEmailTests(TestCase):
    def setUp(self):
        self.user = User.objects.create(email='reviewer@example.com', first_name='Rae')
        requirement = JobRequirement.objects.create(user=self.user, title='Junior Backend Developer')
        self.search = SearchHistory.objects.create(user=self.user, job_requirement=requirement)
        self.request = RequestFactory().get('/')
        self.request.user = self.user

    def test_sends_when_notifications_are_on(self):
        UserSettings.objects.create(user=self.user, email_notifications=True)
        self.assertTrue(send_screening_finished_email(self.request, self.search, 3))
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ['reviewer@example.com'])
        self.assertIn('3 candidates scored', mail.outbox[0].body)

    def test_silent_when_notifications_are_off(self):
        UserSettings.objects.create(user=self.user, email_notifications=False)
        self.assertFalse(send_screening_finished_email(self.request, self.search, 3))
        self.assertEqual(len(mail.outbox), 0)