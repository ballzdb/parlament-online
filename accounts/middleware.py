from django.shortcuts import redirect
from django.urls import reverse
from django.utils.cache import add_never_cache_headers
from django.contrib.auth import logout
from django.http import HttpResponse


class RequirePasswordChangeMiddleware:
    """Restrict temporary-password sessions to password change and logout."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = request.user
        if user.is_authenticated and not user.email_verified_at:
            user_pk = user.pk
            logout(request)
            request.session['pending_email_verification_user_id'] = user_pk
            if request.path not in {reverse('accounts:verification_pending'), reverse('accounts:logout')}:
                response = redirect('accounts:verification_pending')
                add_never_cache_headers(response)
                return response
            user = request.user
        if user.is_authenticated and user.must_change_password:
            allowed = {reverse('accounts:profile'), reverse('accounts:logout')}
            if request.path not in allowed:
                return redirect('accounts:profile')
        response = self.get_response(request)
        if user.is_authenticated or request.path.startswith('/accounts/'):
            response['Referrer-Policy'] = 'same-origin'
            add_never_cache_headers(response)
        return response



class SecurityHeadersMiddleware:
    """Reject oversized bodies before CSRF parsing; block inline and third-party scripts."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        try:
            size = int(request.META.get('CONTENT_LENGTH') or 0)
        except ValueError:
            return HttpResponse(status=400)
        if size < 0:
            return HttpResponse(status=400)
        if size > 13 * 1024 * 1024:
            return HttpResponse('Запит занадто великий.', status=413)
        response = self.get_response(request)
        response['Content-Security-Policy'] = (
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; font-src 'self'; frame-src https://www.youtube-nocookie.com; "
            "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
        )
        response['Permissions-Policy'] = 'camera=(), microphone=(), geolocation=()'
        return response
