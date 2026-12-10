from django.shortcuts import redirect
from django.urls import reverse
from django.utils.cache import add_never_cache_headers


class RequirePasswordChangeMiddleware:
    """Restrict temporary-password sessions to password change and logout."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = request.user
        if user.is_authenticated and user.must_change_password:
            allowed = {reverse('accounts:profile'), reverse('accounts:logout')}
            if request.path not in allowed:
                return redirect('accounts:profile')
        response = self.get_response(request)
        if user.is_authenticated or request.path.startswith('/accounts/'):
            add_never_cache_headers(response)
        return response
