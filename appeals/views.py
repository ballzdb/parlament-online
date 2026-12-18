from __future__ import annotations

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render

from accounts.models import AuditLog, User
from accounts.security import consume, may_write, primary_admin, verified
from ideas.models import Idea
from .forms import AppealForm, AppealStaffForm
from .models import Appeal


def appeal_list(request):
    staff = verified(request.user) and (request.user.has_role(User.Role.SECRETARY) or primary_admin(request.user))
    if staff:
        queryset = Appeal.objects.all()
    elif request.user.is_authenticated:
        queryset = Appeal.objects.filter(
            Q(author=request.user) | Q(visibility=Appeal.Visibility.PUBLIC, public_approved=True)
        )
    else:
        queryset = Appeal.objects.publicly_visible()
    return render(request, 'appeals/list.html', {
        'appeals': queryset.distinct().select_related('author', 'related_idea'),
        'can_manage_appeals': staff,
    })


@login_required
def appeal_create(request):
    idea_id = request.POST.get('related_idea_id') or request.GET.get('idea')
    idea = None
    initial = {}
    if idea_id:
        try:
            idea_id = int(idea_id)
        except (TypeError, ValueError):
            raise Http404
        idea = get_object_or_404(
            Idea,
            pk=idea_id,
            author=request.user,
            moderation_status=Idea.ModerationStatus.REJECTED,
        )
        initial = {
            'kind': Appeal.Kind.MODERATION,
            'subject': f'Оскарження рішення щодо ідеї «{idea.title}»',
            'visibility': Appeal.Visibility.PRIVATE,
        }

    if request.method == 'POST':
        data = request.POST.copy()
        if idea:
            data.update(kind=Appeal.Kind.MODERATION, visibility=Appeal.Visibility.PRIVATE)
        form = AppealForm(data, initial=initial)
        if form.is_valid():
            if not consume('appeal-submission', str(request.user.pk), 20, 86400):
                messages.error(request, 'До 20 звернень на добу. Спробуйте пізніше.')
                return redirect('appeals:list')
            appeal = form.save(commit=False)
            appeal.author = request.user
            if idea:
                appeal.related_idea = idea
                appeal.kind = Appeal.Kind.MODERATION
                appeal.visibility = Appeal.Visibility.PRIVATE
            if request.user.is_temporarily_restricted:
                appeal.visibility = Appeal.Visibility.PRIVATE
            appeal.public_approved = False
            appeal.save()
            messages.success(request, 'Звернення надіслано. Публічні звернення з’являться після перевірки секретарем.')
            return redirect('appeals:list')
    else:
        form = AppealForm(initial=initial)

    return render(request, 'appeals/create.html', {'form': form, 'idea': idea})


@login_required
def appeal_manage(request, pk):
    if not verified(request.user) or not (request.user.has_role(User.Role.SECRETARY) or primary_admin(request.user)) or (request.method == 'POST' and not may_write(request.user)):
        raise PermissionDenied

    appeal = get_object_or_404(
        Appeal.objects.select_related('author', 'related_idea'),
        pk=pk,
    )
    if request.method == 'POST':
        form = AppealStaffForm(request.POST, instance=appeal)
        if form.is_valid():
            form.save()
            AuditLog.objects.create(
                action='appeal_updated',
                user=request.user,
                email=request.user.email,
                details=f'Appeal #{appeal.pk} status changed to {appeal.status}',
            )
            messages.success(request, 'Відповідь і стан звернення оновлено.')
            return redirect('appeals:list')
    else:
        form = AppealStaffForm(instance=appeal)

    return render(request, 'appeals/manage.html', {'form': form, 'appeal': appeal})
