"""Shared, database-backed authentication throttles and privilege checks."""
from datetime import timedelta
from hashlib import sha256
from secrets import randbelow

from django.db import transaction
from django.utils import timezone

from .models import AuthThrottle, PRIMARY_ADMIN_EMAIL


def verified(user):
    return bool(user.is_authenticated and user.is_active and user.email_verified_at)


def primary_admin(user):
    return bool(verified(user) and user.is_staff and user.is_superuser
                and user.email.casefold() == PRIMARY_ADMIN_EMAIL.casefold())


def may_write(user):
    return verified(user) and not user.is_temporarily_restricted


def throttle_key(scope, value):
    return sha256(f'{scope}:{value}'.encode()).hexdigest()


def consume(scope, value, limit, seconds):
    """Reserve a request atomically across workers; no Redis setup is required."""
    key = throttle_key(scope, value)
    now = timezone.now()
    if randbelow(100) == 0:
        AuthThrottle.objects.filter(expires_at__lte=now).delete()
    with transaction.atomic():
        bucket, _ = AuthThrottle.objects.select_for_update().get_or_create(
            key=key, defaults={'count': 0, 'expires_at': now + timedelta(seconds=seconds)})
        if bucket.expires_at <= now:
            bucket.count = 0
            bucket.expires_at = now + timedelta(seconds=seconds)
        if bucket.count >= limit:
            return False
        bucket.count += 1
        bucket.save(update_fields=['count', 'expires_at'])
        return True


def clear(scope, value):
    AuthThrottle.objects.filter(key=throttle_key(scope, value)).delete()


def count(scope, value):
    return AuthThrottle.objects.filter(key=throttle_key(scope, value),
        expires_at__gt=timezone.now()).values_list('count', flat=True).first() or 0
