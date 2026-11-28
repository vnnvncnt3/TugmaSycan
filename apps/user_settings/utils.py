def fair_review_default(user):
    """The user's saved Fair Review preference (False if they have no settings row yet)."""
    return bool(getattr(getattr(user, 'usersettings', None), 'default_fair_review', False))


def default_export_format(user):
    """'csv' or 'pdf', from the user's saved Default export format (CSV if they have no settings row yet)."""
    saved = getattr(getattr(user, 'usersettings', None), 'export_format', 'CSV')
    return saved.lower()