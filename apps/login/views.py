from django.contrib.auth import login, logout
from django.shortcuts import render, redirect
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from .forms import LoginForm


def _next_url(request):
    """The page the user was heading to before being asked to log in, if it is safe to go there."""
    target = request.POST.get("next") or request.GET.get("next", "")
    is_safe = url_has_allowed_host_and_scheme(
        target, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    )
    return target if target and is_safe else ""


def login_view(request):
    if request.user.is_authenticated:
        return redirect("home:home")

    if request.method == "POST":
        form = LoginForm(request, data=request.POST)
        if form.is_valid():
            user = form.get_user()
            login(request, user)
            return redirect(_next_url(request) or "home:home")
    else:
        form = LoginForm()
    return render(request, "login/login.html", {"form": form})


@require_POST
def logout_view(request):
    logout(request)
    return redirect("login:login")