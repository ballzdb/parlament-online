"""Repair the existing, verified owner's privileges once, without re-enabling auto-promotion."""
from django.contrib.sessions.backends.db import SessionStore
from django.db import migrations
from django.utils import timezone


# Frozen designated owner from the application's existing configuration.
OWNER_EMAIL = 'ye74@khul.ukr.education'


def restore_verified_owner(apps, schema_editor):
    alias = schema_editor.connection.alias
    User = apps.get_model('accounts', 'User')
    AuditLog = apps.get_model('accounts', 'AuditLog')
    Session = apps.get_model('sessions', 'Session')
    matches = list(User.objects.using(alias).select_for_update().filter(
        email__iexact=OWNER_EMAIL
    )[:2])
    # Refuse ambiguous records, unverified accounts, and disabled accounts.
    if len(matches) != 1:
        return
    owner = matches[0]
    if (not owner.is_active or not owner.email_verified_at or owner.must_change_password
            or (owner.is_staff and owner.is_superuser)):
        return

    User.objects.using(alias).filter(pk=owner.pk).update(is_staff=True, is_superuser=True)
    AuditLog.objects.using(alias).create(
        user_id=owner.pk, email=owner.email, action='primary_admin_restored',
        details='One-time release repair of the verified designated owner; application roles unchanged.',
    )
    # Existing ordinary-user sessions must not silently acquire admin access.
    # Keep every other user's session intact; the owner signs in again.
    store = SessionStore()
    session_keys = []
    for session in Session.objects.using(alias).filter(expire_date__gt=timezone.now()).iterator():
        if str(store.decode(session.session_data).get('_auth_user_id', '')) == str(owner.pk):
            session_keys.append(session.session_key)
    if session_keys:
        Session.objects.using(alias).filter(session_key__in=session_keys).delete()


class Migration(migrations.Migration):
    atomic = True
    dependencies = [('accounts', '0011_auththrottle'), ('sessions', '0001_initial')]
    operations = [migrations.RunPython(restore_verified_owner, migrations.RunPython.noop)]
