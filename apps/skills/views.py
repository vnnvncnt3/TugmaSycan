from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Count, Exists, OuterRef, Q
from django.db.models.functions import Lower
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from .forms import SkillAliasForm, SkillForm
from .models import Skill, SkillAlias

PAGE_SIZE = 30


def _querystring(request):
    params = request.GET.copy()
    params.pop('page', None)
    return params.urlencode()


@login_required
def skill_list_view(request):
    # Skills are shared by every user; any signed-in user may add one.
    if request.method == 'POST':
        form = SkillForm(request.POST)
        if form.is_valid():
            skill = form.save()
            messages.success(request, f'Added "{skill.skill_name}" to the library.')
            return redirect('skills:list')
    else:
        form = SkillForm()

    q = request.GET.get('q', '').strip()
    scope = request.GET.get('scope', '')

    # Usage counts are limited to the current user's own resumes and requirements.
    skills = Skill.objects.annotate(
        resume_count=Count(
            'resume_skills',
            filter=Q(resume_skills__resume__batch__user=request.user),
            distinct=True,
        ),
        requirement_count=Count(
            'requirement_criteria',
            filter=Q(requirement_criteria__job_requirement__user=request.user),
            distinct=True,
        ),
    ).prefetch_related('aliases').order_by(Lower('skill_name'))

    if q:
        matches_a_synonym = Exists(SkillAlias.objects.filter(skill=OuterRef('pk'), alias__icontains=q))
        skills = skills.filter(Q(skill_name__icontains=q) | matches_a_synonym)
    if scope == 'resumes':
        skills = skills.filter(resume_count__gt=0)
    elif scope == 'requirements':
        skills = skills.filter(requirement_count__gt=0)
    else:
        scope = ''

    page_obj = Paginator(skills, PAGE_SIZE).get_page(request.GET.get('page'))
    return render(request, 'skills/skill_list.html', {
        'form': form,
        'page_obj': page_obj,
        'q': q,
        'scope': scope,
        'querystring': _querystring(request),
        'has_filters': bool(q or scope),
        'total_skills': Skill.objects.count(),
    })


def _back_to_list(request):
    """Return to the page the person came from (with its search and page), if that address is safe."""
    target = request.POST.get('next', '')
    if target and url_has_allowed_host_and_scheme(target, allowed_hosts={request.get_host()},
                                                  require_https=request.is_secure()):
        return redirect(target)
    return redirect('skills:list')


@login_required
@require_POST
def alias_add_view(request):
    form = SkillAliasForm(request.POST)
    if form.is_valid():
        alias = form.save()
        messages.success(request, f'Added the synonym "{alias.alias}" to "{alias.skill.skill_name}".')
    else:
        problem = next(iter(form.errors.values()))[0] if form.errors else 'Could not add that synonym.'
        messages.error(request, problem)
    return _back_to_list(request)


@login_required
@require_POST
def alias_delete_view(request, pk):
    alias = get_object_or_404(SkillAlias.objects.select_related('skill'), pk=pk)
    alias.delete()
    messages.success(request, f'Removed the synonym "{alias.alias}" from "{alias.skill.skill_name}".')
    return _back_to_list(request)