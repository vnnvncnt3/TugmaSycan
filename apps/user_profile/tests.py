import shutil
import tempfile
from io import BytesIO

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from apps.users.models import User

TEMP_MEDIA = tempfile.mkdtemp()


def make_user(email):
    user = User.objects.create(email=email, first_name='Ana', last_name='Reyes', role='OT')
    user.set_password('Str0ng!pass99')
    user.save()
    return user


def account_data(**extra):
    data = {'save_account': '1', 'first_name': 'Ana', 'last_name': 'Reyes', 'email': 'ana@example.com',
            'role': 'OT', 'organization': 'CIT-U', 'department': ''}
    data.update(extra)
    return data


def tiny_png(name='me.png'):
    buffer = BytesIO()
    Image.new('RGB', (4, 4), 'red').save(buffer, 'PNG')
    return SimpleUploadedFile(name, buffer.getvalue(), content_type='image/png')


@override_settings(MEDIA_ROOT=TEMP_MEDIA)
class ProfileTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(TEMP_MEDIA, ignore_errors=True)
        super().tearDownClass()

    def setUp(self):
        self.user = make_user('ana@example.com')
        self.client.force_login(self.user)
        self.url = reverse('user_profile:profile')

    def test_email_can_be_changed_and_is_saved_lowercase(self):
        self.client.post(self.url, account_data(email='New.Ana@Example.com'))
        self.user.refresh_from_db()
        self.assertEqual(self.user.email, 'new.ana@example.com')

    def test_email_used_by_someone_else_is_rejected(self):
        make_user('ben@example.com')
        response = self.client.post(self.url, account_data(email='BEN@example.com'))
        self.assertEqual(response.status_code, 200)
        self.user.refresh_from_db()
        self.assertEqual(self.user.email, 'ana@example.com')

    def test_saving_shows_a_success_message(self):
        response = self.client.post(self.url, account_data(first_name='Anna'), follow=True)
        self.assertContains(response, 'Your profile was updated.')

    def test_a_text_file_is_not_accepted_as_an_avatar(self):
        fake = SimpleUploadedFile('evil.txt', b'not an image', content_type='text/plain')
        response = self.client.post(self.url, account_data(avatar=fake))
        self.assertEqual(response.status_code, 200)
        self.user.refresh_from_db()
        self.assertFalse(self.user.avatar)

    def test_an_image_is_accepted_as_an_avatar(self):
        self.client.post(self.url, account_data(avatar=tiny_png()))
        self.user.refresh_from_db()
        self.assertTrue(self.user.avatar)

    def test_rejected_input_does_not_leak_into_the_page_header(self):
        make_user('ben@example.com')
        response = self.client.post(self.url, account_data(first_name='Changed', email='ben@example.com'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.wsgi_request.user.first_name, 'Ana')

    def test_password_change_keeps_the_user_logged_in(self):
        response = self.client.post(self.url, {
            'change_password': '1', 'old_password': 'Str0ng!pass99',
            'new_password1': 'An0ther!pass77', 'new_password2': 'An0ther!pass77',
        }, follow=True)
        self.assertContains(response, 'Your password was changed.')
        self.assertIn('_auth_user_id', self.client.session)