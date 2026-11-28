from django import forms
from django.contrib.auth.forms import AuthenticationForm

from apps.users.models import User


class LoginForm(AuthenticationForm):
    username = forms.CharField(
        widget=forms.TextInput(attrs={'placeholder': 'Enter your email'})
    )
    password = forms.CharField(
        widget=forms.PasswordInput(attrs={'placeholder': '••••••••'})
    )

    def clean_username(self):
        """Match the email without caring about capital letters, using the spelling saved on the account."""
        entered = self.cleaned_data['username'].strip()
        saved = User.objects.filter(email__iexact=entered).values_list('email', flat=True).first()
        return saved or entered