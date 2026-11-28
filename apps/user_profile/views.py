from django.contrib import messages
from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordChangeForm
from django.shortcuts import render, redirect

from apps.users.models import User

from .forms import AccountForm, ProfileForm
from .models import Profile


@login_required
def profile_view(request):
    profile, _ = Profile.objects.get_or_create(user=request.user)

    account_form = AccountForm(instance=request.user)
    profile_form = ProfileForm(instance=profile)
    password_form = PasswordChangeForm(user=request.user)

    if request.method == 'POST':
        if 'save_account' in request.POST:
            # A fresh copy of the user, so rejected input never shows up in the page header.
            account_form = AccountForm(request.POST, request.FILES, instance=User.objects.get(pk=request.user.pk))
            profile_form = ProfileForm(request.POST, instance=profile)
            if account_form.is_valid() and profile_form.is_valid():
                account_form.save()
                profile_form.save()
                messages.success(request, 'Your profile was updated.')
                return redirect('user_profile:profile')

        elif 'change_password' in request.POST:
            password_form = PasswordChangeForm(user=request.user, data=request.POST)
            if password_form.is_valid():
                user = password_form.save()
                update_session_auth_hash(request, user)
                messages.success(request, 'Your password was changed.')
                return redirect('user_profile:profile')

    return render(request, 'profile/profile.html', {
        'account_form': account_form,
        'profile_form': profile_form,
        'password_form': password_form,
    })