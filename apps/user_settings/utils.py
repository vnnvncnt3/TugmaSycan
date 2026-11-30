import logging

from django.conf import settings
from django.core.mail import send_mail
from django.urls import reverse

logger = logging.getLogger(__name__)

def fair_review_default(user):
    """The user's saved Fair Review preference (False if they have no settings row yet)."""
    return bool(getattr(getattr(user, 'usersettings', None), 'default_fair_review', False))


def default_export_format(user):
    """'csv' or 'pdf', from the user's saved Default export format (CSV if they have no settings row yet)."""
    saved = getattr(getattr(user, 'usersettings', None), 'export_format', 'CSV')
    return saved.lower()



def email_notifications_enabled(user):
    """The user's saved Email notifications preference (on if they have no settings row yet, like the model default)."""
    return bool(getattr(getattr(user, 'usersettings', None), 'email_notifications', True))


def send_screening_finished_email(request, search, scored):
    """Email the signed-in user that a screening finished. Returns True if an email was sent."""
    user = request.user
    if not user.email or not email_notifications_enabled(user):
        return False

    link = request.build_absolute_uri(reverse('search_history:detail', args=[search.pk]))
    title = search.job_requirement.title
    body = (
        f'Hi {user.first_name or "there"},\n\n'
        f'Your screening for "{title}" has finished: {scored} candidate{"s" if scored != 1 else ""} scored.\n\n'
        f'View the ranked results: {link}\n\n'
        'You are receiving this because Email notifications is turned on in your TugmaSycan settings.\n'
    )
    try:
        send_mail(f'TugmaSycan: screening finished for {title}', body, settings.DEFAULT_FROM_EMAIL, [user.email])
    except Exception:
        logger.exception('Could not send the screening notification email.')
        return False
    return True