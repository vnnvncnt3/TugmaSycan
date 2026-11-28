from datetime import date, timedelta

from django.test import TestCase
from django.urls import reverse

from apps.users.models import User


def form_data(email='ana@example.com', **extra):
    data = {
        'first_name': 'Ana', 'last_name': 'Reyes', 'email': email, 'birth_date': '2000-01-01',
        'role': 'OT', 'organization': 'CIT-U', 'password1': 'Str0ng!pass99', 'password2': 'Str0ng!pass99',
    }
    data.update(extra)
    return data


class RegisterTests(TestCase):
    url = None

    def setUp(self):
        self.url = reverse('register:register')

    def test_register_creates_a_lowercase_email_and_logs_in(self):
        response = self.client.post(self.url, form_data('Ana@Example.COM'))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(User.objects.get().email, 'ana@example.com')
        self.assertIn('_auth_user_id', self.client.session)

    def test_same_email_in_different_capitals_is_rejected(self):
        self.client.post(self.url, form_data('ana@example.com'))
        self.client.logout()
        response = self.client.post(self.url, form_data('ANA@EXAMPLE.COM'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(User.objects.count(), 1)

    def test_future_birth_date_is_rejected(self):
        tomorrow = (date.today() + timedelta(days=1)).isoformat()
        response = self.client.post(self.url, form_data(birth_date=tomorrow))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(User.objects.count(), 0)