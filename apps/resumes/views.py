import os
import hashlib

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.files.storage import default_storage
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, F, Q, Subquery
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.scoring.models import CandidateScore
from apps.skills.models import Skill
from .extraction import parse_resume
from .forms import ALLOWED_EXTENSIONS, MAX_FILE_MB, MAX_FILES, AddResumesForm, RenameBatchForm, UploadBatchForm
from .models import Resume, ResumeBatch
from .sections import anonymize_text, detect_name
from apps.user_settings.utils import fair_review_default
from django.http import FileResponse, Http404

BATCH_PAGE_SIZE = 10
RESUME_PAGE_SIZE = 20


def _querystring(request):
    """Current GET params without 'page', for pagination links."""
    params = request.GET.copy()
    params.pop('page', None)
    return params.urlencode()


def _guess_name(filename):
    # STUB: placeholder until text extraction fills in the real candidate name.
    stem = os.path.splitext(os.path.basename(filename))[0]
    return stem.replace('_', ' ').replace('-', ' ').strip().title()[:100] or 'Unnamed candidate'


def _upload_context():
    return {
        'allowed_extensions': ', '.join(e.lstrip('.').upper() for e in ALLOWED_EXTENSIONS),
        'accept': ','.join(ALLOWED_EXTENSIONS),
        'max_mb': MAX_FILE_MB,
        'max_files': MAX_FILES,
    }


def _file_hash(uploaded):
    """SHA-256 of the file's content, so the same resume is recognised even when it is renamed."""
    digest = hashlib.sha256()
    for chunk in uploaded.chunks():
        digest.update(chunk)
    uploaded.seek(0)
    return digest.hexdigest()


def _find_duplicates(user, files, hashes):
    """Names of files whose content was already uploaded by this user, or appears twice in this upload."""
    known = {
        r.file_hash: r
        for r in Resume.objects.filter(batch__user=user, file_hash__in=hashes).select_related('batch')
    }
    duplicates, seen = [], set()
    for uploaded, digest in zip(files, hashes):
        earlier = known.get(digest)
        if earlier:
            duplicates.append(f'{uploaded.name} (already in "{earlier.batch.batch_name}")')
        elif digest in seen:
            duplicates.append(f'{uploaded.name} (listed twice in this upload)')
        seen.add(digest)
    return duplicates


def _duplicate_warning(duplicates):
    shown = '; '.join(duplicates[:5])
    extra = f' and {len(duplicates) - 5} more' if len(duplicates) > 5 else ''
    return f'Possible duplicates were saved too: {shown}{extra}. You can remove them from the batch page.'


def _store_and_parse(user, batch, files):
    """Save each file, create its Resume row and run extraction.

    Returns (how many need attention, a list of possible duplicates).
    """
    hashes = [_file_hash(f) for f in files]
    duplicates = _find_duplicates(user, files, hashes)

    skills = list(Skill.objects.prefetch_related('aliases'))
    resumes = []
    for f, digest in zip(files, hashes):
        stored_path = default_storage.save(f'resumes/{user.pk}/{f.name}', f, max_length=255)
        resumes.append(Resume.objects.create(
            batch=batch,
            candidate_name=_guess_name(f.name),
            candidate_email='',
            file_path=stored_path,
            file_hash=digest,
            status=Resume.Status.UPLOADED,
        ))

    bad = 0
    for resume in resumes:
        parse_resume(resume, skills)
        resume.refresh_from_db(fields=['status'])
        if resume.status in [Resume.Status.REJECTED, Resume.Status.FAILED]:
            bad += 1
    return bad, duplicates


def _refresh_batch_status(batch):
    """Recompute the batch status from its resumes (used after adding or removing resumes)."""
    total = batch.resumes.count()
    if not total:
        return
    bad = batch.resumes.filter(status__in=[Resume.Status.REJECTED, Resume.Status.FAILED]).count()
    if bad == total:
        batch.status = ResumeBatch.Status.FAILED
    elif bad:
        batch.status = ResumeBatch.Status.PARTIALLY_FAILED
    else:
        batch.status = ResumeBatch.Status.COMPLETED
    batch.save(update_fields=['status'])


@login_required
def batch_list_view(request):
    status = request.GET.get('status', '')
    q = request.GET.get('q', '').strip()

    batches = (
        ResumeBatch.objects.filter(user=request.user)
        .annotate(
            resume_count=Count('resumes'),
            attention_count=Count(
                'resumes',
                filter=Q(resumes__status__in=[Resume.Status.REJECTED, Resume.Status.FAILED]),
            ),
        )
        .order_by('-upload_at')
    )
    if status in ResumeBatch.Status.values:
        batches = batches.filter(status=status)
    else:
        status = ''
    if q:
        batches = batches.filter(batch_name__icontains=q)

    # SUBQUERY: the inner query lists the batches that appear in this user's saved screenings;
    # the outer query keeps (or excludes) the batches whose id is in that list.
    screened = request.GET.get('screened', '')
    screened_batch_ids = (
        CandidateScore.objects.filter(search_history__user=request.user)
        .values('resume__batch_id')
    )
    if screened == 'yes':
        batches = batches.filter(pk__in=Subquery(screened_batch_ids))
    elif screened == 'no':
        batches = batches.exclude(pk__in=Subquery(screened_batch_ids))
    else:
        screened = ''

    page_obj = Paginator(batches, BATCH_PAGE_SIZE).get_page(request.GET.get('page'))
    return render(request, 'resumes/batch_list.html', {
        'page_obj': page_obj,
        'status_choices': ResumeBatch.Status.choices,
        'current_status': status,
        'current_screened': screened,
        'q': q,
        'querystring': _querystring(request),
        'has_filters': bool(status or q or screened),
    })


@login_required
def upload_view(request):
    if request.method == 'POST':
        form = UploadBatchForm(request.POST, request.FILES)
        if form.is_valid():
            files = form.cleaned_data['files']
            with transaction.atomic():
                batch = ResumeBatch.objects.create(user=request.user, batch_name=form.cleaned_data['batch_name'])
                bad, duplicates = _store_and_parse(request.user, batch, files)
                _refresh_batch_status(batch)

            if duplicates:
                messages.warning(request, _duplicate_warning(duplicates))    
                
            messages.success(
                request,
                f'Saved {len(files)} resume{"s" if len(files) != 1 else ""} to "{batch.batch_name}". '
                f'{len(files) - bad} read successfully, {bad} need attention.',
            )

            return redirect('resumes:batch_detail', pk=batch.pk)
    else:
        form = UploadBatchForm(initial={'batch_name': f'Batch {timezone.localdate():%b %d, %Y}'})

    return render(request, 'resumes/upload.html', {'form': form, **_upload_context()})


@login_required
def batch_detail_view(request, pk):
    batch = get_object_or_404(ResumeBatch, pk=pk, user=request.user)
    status = request.GET.get('status', '')
    q = request.GET.get('q', '').strip()

    resumes = batch.resumes.annotate(skill_count=Count('resume_skills')).order_by('candidate_name', 'pk')
    if status in Resume.Status.values:
        resumes = resumes.filter(status=status)
    else:
        status = ''
    if q:
        resumes = resumes.filter(Q(candidate_name__icontains=q) | Q(candidate_email__icontains=q))

    page_obj = Paginator(resumes, RESUME_PAGE_SIZE).get_page(request.GET.get('page'))
    page_obj.object_list = list(page_obj.object_list)
    for resume in page_obj.object_list:
        resume.file_name = os.path.basename(resume.file_path)

    stats = batch.resumes.aggregate(
        total=Count('pk'),
        parsed=Count('pk', filter=Q(status__in=[Resume.Status.PARSED, Resume.Status.SCORED])),
        attention=Count('pk', filter=Q(status__in=[Resume.Status.REJECTED, Resume.Status.FAILED])),
    )
    return render(request, 'resumes/batch_detail.html', {
        'batch': batch,
        'stats': stats,
        'page_obj': page_obj,
        'status_choices': Resume.Status.choices,
        'current_status': status,
        'q': q,
        'querystring': _querystring(request),
        'has_filters': bool(status or q),
        'fair_default': fair_review_default(request.user),
    })


@login_required
@require_POST
def batch_delete_view(request, pk):
    batch = get_object_or_404(ResumeBatch, pk=pk, user=request.user)
    stored_paths = list(batch.resumes.values_list('file_path', flat=True))
    name = batch.batch_name
    batch.delete()  # resumes, parsed entries and scores cascade
    for path in stored_paths:
        default_storage.delete(path)
    messages.success(request, f'Deleted batch "{name}" and its resumes.')
    return redirect('resumes:batch_list')

@login_required
@require_POST
def batch_bulk_delete_view(request):
    ids = [i for i in request.POST.getlist('batches') if i.isdigit()]
    batches = ResumeBatch.objects.filter(user=request.user, pk__in=ids)
    count = batches.count()
    if not count:
        messages.warning(request, 'Select at least one batch to delete.')
        return redirect('resumes:batch_list')
    stored_paths = list(Resume.objects.filter(batch__in=batches).values_list('file_path', flat=True))
    batches.delete()  # resumes, parsed entries and scores cascade
    for path in stored_paths:
        default_storage.delete(path)
    messages.success(request, f'Deleted {count} batch{"" if count == 1 else "es"} and their resumes.')
    return redirect('resumes:batch_list')


@login_required
@require_POST
def batch_rename_view(request, pk):
    batch = get_object_or_404(ResumeBatch, pk=pk, user=request.user)
    form = RenameBatchForm(request.POST)
    if form.is_valid():
        batch.batch_name = form.cleaned_data['batch_name']
        batch.save(update_fields=['batch_name'])
        messages.success(request, 'Batch renamed.')
    else:
        messages.error(request, 'Enter a batch name of up to 100 characters.')
    return redirect('resumes:batch_detail', pk=batch.pk)


@login_required
def batch_add_resumes_view(request, pk):
    batch = get_object_or_404(ResumeBatch, pk=pk, user=request.user)
    if request.method == 'POST':
        form = AddResumesForm(request.POST, request.FILES)
        if form.is_valid():
            files = form.cleaned_data['files']
            existing = batch.resumes.count()
            if existing + len(files) > MAX_FILES:
                form.add_error('files', f'A batch can hold at most {MAX_FILES} resumes; this one already has {existing}.')
            else:
                with transaction.atomic():
                    bad, duplicates = _store_and_parse(request.user, batch, files)
                    _refresh_batch_status(batch)

                if duplicates:
                    messages.warning(request, _duplicate_warning(duplicates))

                messages.success(
                    request,
                    f'Added {len(files)} resume{"s" if len(files) != 1 else ""} to "{batch.batch_name}". '
                    f'{len(files) - bad} read successfully, {bad} need attention.',
                )
                return redirect('resumes:batch_detail', pk=batch.pk)
    else:
        form = AddResumesForm()

    return render(request, 'resumes/add_resumes.html', {'batch': batch, 'form': form, **_upload_context()})


@login_required
@require_POST
def resume_bulk_delete_view(request, pk):
    batch = get_object_or_404(ResumeBatch, pk=pk, user=request.user)
    ids = [i for i in request.POST.getlist('resumes') if i.isdigit()]
    # Filtering by batch means ids from another batch are ignored, not deleted
    resumes = Resume.objects.filter(batch=batch, pk__in=ids)
    count = resumes.count()
    if not count:
        messages.warning(request, 'Select at least one resume to remove.')
        return redirect('resumes:batch_detail', pk=batch.pk)

    stored_paths = list(resumes.values_list('file_path', flat=True))
    resumes.delete()  # parsed entries and scores cascade
    for path in stored_paths:
        default_storage.delete(path)
    _refresh_batch_status(batch)
    messages.success(request, f'Removed {count} resume{"" if count == 1 else "s"} from "{batch.batch_name}".')
    return redirect('resumes:batch_detail', pk=batch.pk)

@login_required
def resume_file_view(request, pk):
    """The original uploaded file: a PDF opens in the browser, a Word file downloads."""
    resume = get_object_or_404(Resume, pk=pk, batch__user=request.user)
    if not default_storage.exists(resume.file_path):
        raise Http404('The original file is no longer stored.')

    name = os.path.basename(resume.file_path)
    is_pdf = name.lower().endswith('.pdf')
    show_inline = is_pdf and request.GET.get('download') != '1'
    response = FileResponse(default_storage.open(resume.file_path, 'rb'), as_attachment=not show_inline, filename=name)
    response['Content-Type'] = 'application/pdf' if is_pdf else 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
    response['X-Content-Type-Options'] = 'nosniff'
    return response

@login_required
def resume_detail_view(request, pk):
    resume = get_object_or_404(Resume.objects.select_related('batch'), pk=pk, batch__user=request.user)
    resume.file_name = os.path.basename(resume.file_path)
    resume.is_pdf = resume.file_name.lower().endswith('.pdf')
    education = list(resume.education_entries.order_by(F('end_date').desc(nulls_first=True), '-start_date'))
    masked_text = anonymize_text(
        resume.raw_text,
        names=[resume.candidate_name, detect_name(resume.raw_text)],
        schools=[e.institution for e in education],
    )
    return render(request, 'resumes/resume_detail.html', {
        'resume': resume,
        'masked_text': masked_text,
        'resume_skills': resume.resume_skills.select_related('skill').order_by('skill__skill_name'),
        'experience': resume.experience_entries.order_by(F('end_date').desc(nulls_first=True), '-start_date'),
        'education': education,
        'certifications': resume.certifications.order_by('-date_obtained'),
        'fair_default': fair_review_default(request.user),
    })