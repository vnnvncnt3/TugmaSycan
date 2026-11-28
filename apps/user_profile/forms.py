from django import forms

from apps.users.models import User

from .models import Profile

MAX_AVATAR_MB = 2


class AccountForm(forms.ModelForm):
    class Meta:
        model = User
        fields = ['first_name', 'last_name', 'email', 'role', 'organization', 'avatar']
        widgets = {
            'avatar': forms.FileInput(attrs={'accept': 'image/*', 'id': 'avatarInput', 'class': 'visually-hidden'}),
        }

    def clean_email(self):
        email = self.cleaned_data['email'].strip().lower()
        if User.objects.filter(email__iexact=email).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError('An account with this email already exists.')
        return email

    def clean_avatar(self):
        avatar = self.cleaned_data.get('avatar')
        uploaded = self.files.get('avatar')
        if uploaded and uploaded.size > MAX_AVATAR_MB * 1024 * 1024:
            raise forms.ValidationError(f'Pick an image under {MAX_AVATAR_MB} MB.')
        return avatar


class ProfileForm(forms.ModelForm):
    class Meta:
        model = Profile
        fields = ['department']