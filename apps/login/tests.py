from django.test import TestCase
from django.urls import reverse

from apps.users.models import User

PASSWORD = 'Str0ng!pass99'


def make_user(email='ana@example.com'):
    user = User.objects.create(email=email, first_name='Ana', last_name='Reyes')
    user.set_password(PASSWORD)
    user.save()
    return user


class LoginTests(TestCase):
    def setUp(self):
        self.user = make_user()
        self.url = reverse('login:login')

    def test_login_goes_home_by_default(self):
        response = self.client.post(self.url, {'username': 'ana@example.com', 'password': PASSWORD})
        self.assertRedirects(response, reverse('home:home'), fetch_redirect_response=False)

    def test_login_returns_to_the_page_that_asked_for_it(self):
        response = self.client.post(f"{self.url}?next={reverse('resumes:batch_list')}",
                                   {'username': 'ana@example.com', 'password': PASSWORD})
        self.assertRedirects(response, reverse('resumes:batch_list'), fetch_redirect_response=False)

    def test_login_ignores_an_outside_next_address(self):
        response = self.client.post(f'{self.url}?next=https://evil.example.com/',
                                    {'username': 'ana@example.com', 'password': PASSWORD})
        self.assertRedirects(response, reverse('home:home'), fetch_redirect_response=False)

    def test_email_is_not_case_sensitive(self):
        response = self.client.post(self.url, {'username': 'ANA@Example.com', 'password': PASSWORD})
        self.assertEqual(response.status_code, 302)
        self.assertIn('_auth_user_id', self.client.session)

    def test_wrong_password_stays_on_the_page(self):
        response = self.client.post(self.url, {'username': 'ana@example.com', 'password': 'wrong'})
        self.assertEqual(response.status_code, 200)

    def test_logged_in_user_is_sent_home(self):
        self.client.force_login(self.user)
        self.assertRedirects(self.client.get(self.url), reverse('home:home'), fetch_redirect_response=False)

    def test_logout_needs_a_post(self):
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(reverse('login:logout')).status_code, 405)
        self.assertRedirects(self.client.post(reverse('login:logout')), self.url, fetch_redirect_response=False)