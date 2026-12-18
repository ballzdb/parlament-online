from django.contrib import admin
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect
from django.urls import include, path, reverse
from urllib.parse import urlencode

from accounts.security import primary_admin
from ideas.views import home


def primary_admin_has_permission(request):
    return primary_admin(request.user) and not request.user.is_temporarily_restricted


def admin_login(request, extra_context=None):
    # Use the single email-verified, throttled login instead of Django's
    # independent password form. The verified session then opens the admin.
    if primary_admin_has_permission(request):
        return redirect('admin:index')
    if request.user.is_authenticated:
        raise PermissionDenied
    return redirect(reverse('accounts:login') + '?' + urlencode({'next': reverse('admin:index')}))


admin.site.has_permission = primary_admin_has_permission
admin.site.login = admin_login

urlpatterns = [
    path('', home, name='home'),
    path('admin/', admin.site.urls),
    path('accounts/', include('accounts.urls')),
    path('ideas/', include('ideas.urls')),
    path('kanban/', include('kanban.urls')),
    path('appeals/', include('appeals.urls')),
    path('support/', include('support.urls')),
    path('moderation/', include('moderation.urls')),
    path('analytics/', include('analytics.urls')),
]
