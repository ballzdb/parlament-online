from __future__ import annotations

from functools import wraps
from django.core.exceptions import PermissionDenied
from accounts.security import may_write, verified


def allowed(request, roles):
    user = request.user
    return verified(user) and (not roles or user.has_role(*roles)) and (
        request.method in ('GET', 'HEAD', 'OPTIONS') or may_write(user))


def requires_roles(*roles):
    def decorator(view_func):
        @wraps(view_func)
        def _wrapped_view(request, *args, **kwargs):
            if not allowed(request, roles):
                raise PermissionDenied
            return view_func(request, *args, **kwargs)
        return _wrapped_view
    return decorator


class RoleRequiredMixin:
    required_roles = ()

    def dispatch(self, request, *args, **kwargs):
        if not allowed(request, self.required_roles):
            raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)
