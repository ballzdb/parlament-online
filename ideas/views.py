from __future__ import annotations

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.views.decorators.http import require_http_methods
from django.core.paginator import Paginator
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import redirect_to_login
from django.db import IntegrityError, transaction
from django.db.models import F, Q
from django.http import Http404, HttpResponseNotAllowed
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from accounts.models import AuditLog, User
from accounts.security import consume, may_write, primary_admin, verified
from appeals.models import Appeal
from .forms import EventCreateForm, IdeaForm, IdeaStatusForm
from .models import Event, Idea, IdeaVote
from .feed_views import feed_context, can_write_feed
from .event_media import attach_event_media
from moderation.models import ModerationEntry


PARLIAMENT_ROLES = (User.Role.MEMBER, User.Role.SECRETARY)


def can_manage_ideas(user):
    return may_write(user) and (primary_admin(user) or user.has_role(User.Role.MODERATOR, *PARLIAMENT_ROLES))


def home(request):
    ideas = Idea.objects.filter(moderation_status=Idea.ModerationStatus.APPROVED).select_related('author').order_by('-created_at')[:6]
    appeals = Appeal.objects.publicly_visible().order_by('-created_at')[:5]
    now = timezone.now()
    events = recent_events = []
    if verified(request.user):
        events = attach_event_media(request.user, Event.objects.filter(starts_at__gte=now).select_related('created_by', 'source_idea')[:6])
        recent_events = attach_event_media(request.user, Event.objects.filter(starts_at__lt=now).select_related('created_by', 'source_idea').order_by('-starts_at', '-pk')[:3])
    context = {
        'ideas': ideas,
        'appeals': appeals,
        'events': events,
        'can_read_events': verified(request.user),
        'recent_events': recent_events,
        'stats': {
            'idea_count': Idea.objects.filter(moderation_status=Idea.ModerationStatus.APPROVED).count(),
            'appeal_count': Appeal.objects.publicly_visible().count(),
        },
    }
    context.update(feed_context(request.user))
    context['can_edit_events'] = can_edit_events(request.user)
    return render(request, 'home.html', context)


def idea_list(request):
    ideas = Idea.objects.select_related('author')
    if not request.user.is_authenticated:
        ideas = ideas.filter(moderation_status=Idea.ModerationStatus.APPROVED)
    elif not can_manage_ideas(request.user):
        ideas = ideas.filter(
            Q(moderation_status=Idea.ModerationStatus.APPROVED) | Q(author=request.user)
        )

    query = request.GET.get('q', '').strip()[:100]
    if query:
        ideas = ideas.filter(Q(title__icontains=query) | Q(body__icontains=query))

    sort = request.GET.get('sort', 'popular')
    ordering = {
        'popular': ('-vote_count', '-created_at'),
        'newest': ('-created_at',),
        'oldest': ('created_at',),
    }
    if sort not in ordering:
        sort = 'popular'
    ideas = ideas.order_by(*ordering[sort])

    paginator = Paginator(ideas, 9)
    page_obj = paginator.get_page(request.GET.get('page'))
    return render(request, 'ideas/list.html', {
        'ideas': page_obj.object_list,
        'page_obj': page_obj,
        'query': query,
        'sort': sort,
        'result_count': paginator.count,
        'can_delete_ideas': can_manage_ideas(request.user),
    })


@login_required
def idea_create(request):
    if request.user.is_temporarily_restricted:
        messages.error(request, f'Подання нових ідей тимчасово обмежено до {timezone.localtime(request.user.restricted_until):%d.%m.%Y %H:%M}. Причина: {request.user.restriction_reason}')
        return redirect('home')
    if request.method == 'POST':
        form = IdeaForm(request.POST)
        if form.is_valid():
            if not consume('idea-submission', str(request.user.pk), 20, 86400):
                messages.error(request, 'До 20 ідей на добу. Спробуйте пізніше.')
                return redirect('ideas:list')
            idea = form.save(commit=False)
            idea.author = request.user
            idea.moderation_status = Idea.ModerationStatus.PENDING
            idea.status = Idea.Status.UNDER_REVIEW
            idea.save()
            messages.success(request, 'Ідею надіслано на модерацію. Вона з’явиться у загальному списку після перевірки.')
            return redirect('ideas:list')
    else:
        form = IdeaForm()
    return render(request, 'ideas/create.html', {'form': form})


def idea_detail(request, pk):
    idea = get_object_or_404(Idea.objects.select_related('author', 'assigned_moderator'), pk=pk)
    is_parliamentarian = may_write(request.user) and request.user.has_role(*PARLIAMENT_ROLES)
    can_delete = can_manage_ideas(request.user)
    if idea.moderation_status != Idea.ModerationStatus.APPROVED and idea.author_id != request.user.pk and not can_delete:
        raise Http404

    has_voted = request.user.is_authenticated and IdeaVote.objects.filter(idea=idea, user=request.user).exists()
    moderation_history = ModerationEntry.objects.filter(target_type='idea', target_id=idea.pk).order_by('created_at')
    status_form = None
    if is_parliamentarian and idea.moderation_status == Idea.ModerationStatus.APPROVED:
        if request.method == 'POST' and 'status' in request.POST:
            status_form = IdeaStatusForm(request.POST, instance=idea)
            if status_form.is_valid():
                status_form.save()
                messages.success(request, 'Статус ідеї оновлено.')
                return redirect('ideas:detail', pk=idea.pk)
        else:
            status_form = IdeaStatusForm(instance=idea)

    if request.method == 'POST' and 'status' in request.POST and not is_parliamentarian:
        raise PermissionDenied

    if request.method == 'POST' and 'vote' in request.POST:
        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path())
        if request.user.is_temporarily_restricted:
            messages.error(request, f'Голосування тимчасово обмежено до {timezone.localtime(request.user.restricted_until):%d.%m.%Y %H:%M}. Причина: {request.user.restriction_reason}')
        elif idea.moderation_status != Idea.ModerationStatus.APPROVED:
            messages.error(request, 'Голосування за ідею ще не відкрите.')
        elif has_voted:
            messages.error(request, 'Ви вже голосували за цю ідею.')
        else:
            try:
                with transaction.atomic():
                    IdeaVote.objects.create(idea=idea, user=request.user)
                    Idea.objects.filter(pk=idea.pk).update(vote_count=F('vote_count') + 1)
                messages.success(request, 'Ваш голос додано.')
            except IntegrityError:
                messages.error(request, 'Ви вже голосували за цю ідею.')
        return redirect('ideas:detail', pk=idea.pk)

    return render(request, 'ideas/detail.html', {
        'idea': idea,
        'has_voted': has_voted,
        'status_form': status_form,
        'is_parliamentarian': is_parliamentarian,
        'can_delete_ideas': can_delete,
        'moderation_history': moderation_history,
    })


@login_required
@require_http_methods(['GET', 'POST'])
def event_create(request, pk=None):
    if not can_edit_events(request.user):
        raise PermissionDenied

    idea = get_object_or_404(Idea, pk=pk) if pk is not None else None
    if idea is not None and idea.moderation_status != Idea.ModerationStatus.APPROVED:
        raise Http404
    initial = {'organiser': 'Учнівське самоврядування'}
    if idea is not None:
        initial.update(title=idea.title, description=idea.body)
    if request.method == 'POST':
        form = EventCreateForm(request.POST, initial=initial)
        if form.is_valid():
            event = form.save(commit=False)
            event.source_idea = idea
            event.created_by = request.user
            with transaction.atomic():
                event.save()
                AuditLog.objects.create(action='event_created', user=request.user,
                                        details=f'event_id={event.pk}')
            if event.starts_at < timezone.now():
                messages.success(request, 'Подію створено та додано до архіву.')
            else:
                messages.success(request, 'Подію створено та додано до найближчих заходів.')
            if idea is not None:
                return redirect('ideas:detail', pk=idea.pk)
            return redirect('ideas:event_detail', pk=event.pk)
    else:
        form = EventCreateForm(initial=initial)
    return render(request, 'ideas/event_create.html', {'form': form, 'idea': idea})


def can_delete_events(user):
    return may_write(user) and primary_admin(user)


def can_edit_events(user):
    return may_write(user) and (primary_admin(user) or user.has_role(*PARLIAMENT_ROLES))


@login_required
def event_list(request):
    now = timezone.now()
    upcoming = Event.objects.filter(starts_at__gte=now).select_related('created_by', 'source_idea')
    past = Event.objects.filter(starts_at__lt=now).select_related('created_by', 'source_idea').order_by('-starts_at')
    return render(request, 'ideas/events.html', {'upcoming_events': upcoming, 'past_events': past, 'can_delete_events': can_delete_events(request.user), 'can_edit_events': can_edit_events(request.user), 'feed_can_write': can_write_feed(request.user)})


@login_required
def event_detail(request, pk):
    event = get_object_or_404(Event.objects.select_related('created_by', 'source_idea'), pk=pk)
    attach_event_media(request.user, [event])
    return render(request, 'ideas/event_detail.html', {'event': event, 'can_delete_events': can_delete_events(request.user), 'can_edit_events': can_edit_events(request.user), **feed_context(request.user, event)})


@login_required
def event_edit(request, pk):
    if not can_edit_events(request.user):
        raise PermissionDenied
    event = get_object_or_404(Event, pk=pk)
    if request.method == 'POST':
        form = EventCreateForm(request.POST, instance=event)
        if form.is_valid():
            form.save()
            messages.success(request, 'Інформацію про подію оновлено.')
            return redirect('ideas:event_detail', pk=event.pk)
    else:
        form = EventCreateForm(instance=event)
    return render(request, 'ideas/event_edit.html', {'form': form, 'event': event})


@login_required
@require_http_methods(['GET', 'POST'])
def event_delete(request, pk):
    if not can_delete_events(request.user):
        raise PermissionDenied
    if request.method == 'POST':
        if request.POST.get('confirm') != 'yes':
            messages.error(request, 'Підтвердьте видалення події.')
            return redirect('ideas:event_delete', pk=pk)
        with transaction.atomic():
            event = get_object_or_404(Event.objects.select_for_update(), pk=pk)
            AuditLog.objects.create(action='event_deleted', user=request.user,
                                    details=f'event_id={event.pk}')
            # Linked publications and the original idea are retained by SET_NULL.
            event.delete()
        messages.success(request, 'Подію видалено. Пов’язані ідеї та публікації збережено.')
        return redirect('ideas:events')
    event = get_object_or_404(Event, pk=pk)
    return render(request, 'ideas/event_delete.html', {'event': event})


@login_required
def idea_delete(request, pk):
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    if not can_manage_ideas(request.user):
        from django.core.exceptions import PermissionDenied
        raise PermissionDenied

    with transaction.atomic():
        idea = get_object_or_404(Idea.objects.select_for_update(), pk=pk)
        AuditLog.objects.create(action='idea_deleted', email=request.user.email, user=request.user,
                                details=f'Idea #{idea.pk} deleted')
        idea.delete()
    messages.success(request, 'Ідею видалено.')
    return redirect('ideas:list')
