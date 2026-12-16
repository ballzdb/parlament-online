from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Prefetch, Q
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST

from accounts.models import AuditLog, PRIMARY_ADMIN_EMAIL, User
from .feed_forms import ParliamentPostForm
from .models import Event, ParliamentPhoto, ParliamentPost


def can_read_feed(user):
    return bool(user.is_authenticated and user.is_active and (
        user.email_verified_at or (user.is_superuser and user.email.casefold() == PRIMARY_ADMIN_EMAIL.casefold())
    ))


def can_write_feed(user):
    return can_read_feed(user) and not user.is_temporarily_restricted and user.has_role(
        User.Role.MEMBER, User.Role.COMMISSION_HEAD, User.Role.SECRETARY
    )


def can_review_feed(user):
    return can_read_feed(user) and not user.is_temporarily_restricted and (
        user.has_role(User.Role.SECRETARY, User.Role.MODERATOR) or
        (user.is_superuser and user.email.casefold() == PRIMARY_ADMIN_EMAIL.casefold())
    )


def can_edit_post(user, post):
    return can_write_feed(user) and post.author_id == user.pk


def can_see_post(user, post):
    return can_read_feed(user) and (
        post.status == ParliamentPost.Status.PUBLISHED or
        post.author_id == user.pk or can_review_feed(user)
    )


def post_queryset():
    return ParliamentPost.objects.select_related('event').prefetch_related(
        Prefetch('photos', queryset=ParliamentPhoto.objects.only('id', 'post_id', 'width', 'height'))
    )


def published_posts(user, event=None):
    if not can_read_feed(user):
        return ParliamentPost.objects.none()
    qs = post_queryset().filter(status=ParliamentPost.Status.PUBLISHED)
    if event is not None:
        qs = qs.filter(event=event)
    return qs


def feed_context(user, event=None):
    return {
        'feed_can_read': can_read_feed(user),
        'feed_can_write': can_write_feed(user),
        'feed_can_review': can_review_feed(user),
        'feed_posts': published_posts(user, event)[:3],
    }


def audit(user, action, pk):
    AuditLog.objects.create(user=user, action=action, details=f'post_id={pk}')


@login_required
@never_cache
def feed_list(request):
    if not can_read_feed(request.user):
        raise PermissionDenied
    page = Paginator(published_posts(request.user), 10).get_page(request.GET.get('page'))
    return render(request, 'ideas/feed_list.html', {
        'page_obj': page, 'feed_can_write': can_write_feed(request.user),
        'feed_can_review': can_review_feed(request.user), 'manage': False,
    })


@login_required
@never_cache
def feed_manage(request):
    reviewer = can_review_feed(request.user)
    if not (reviewer or can_write_feed(request.user)):
        raise PermissionDenied
    qs = post_queryset().order_by('-updated_at', '-pk')
    if not reviewer:
        qs = qs.filter(author=request.user)
    page = Paginator(qs, 15).get_page(request.GET.get('page'))
    return render(request, 'ideas/feed_list.html', {
        'page_obj': page, 'feed_can_write': can_write_feed(request.user),
        'feed_can_review': reviewer, 'manage': True,
    })


@login_required
@never_cache
def feed_detail(request, pk):
    post = get_object_or_404(post_queryset(), pk=pk)
    if not can_see_post(request.user, post):
        raise Http404
    return render(request, 'ideas/feed_detail.html', {
        'post': post, 'can_edit': can_edit_post(request.user, post),
        'can_delete': can_edit_post(request.user, post) or can_review_feed(request.user),
        'can_review': can_review_feed(request.user) and post.author_id != request.user.pk,
    })


@login_required
@never_cache
def feed_photo(request, pk):
    if not can_read_feed(request.user):
        raise Http404
    photo = get_object_or_404(ParliamentPhoto.objects.select_related('post'), pk=pk)
    if not can_see_post(request.user, photo.post):
        raise Http404
    response = HttpResponse(bytes(photo.data), content_type='image/jpeg')
    response['X-Content-Type-Options'] = 'nosniff'
    response['Content-Disposition'] = 'inline; filename="photo.jpg"'
    response['Cross-Origin-Resource-Policy'] = 'same-origin'
    return response


@login_required
@require_http_methods(['GET', 'POST'])
@never_cache
def feed_edit(request, pk=None, event_pk=None):
    if not can_write_feed(request.user):
        raise PermissionDenied
    media_event = get_object_or_404(Event, pk=event_pk) if event_pk is not None else None
    post = get_object_or_404(ParliamentPost, pk=pk) if pk else ParliamentPost(author=request.user, event=media_event)
    if pk and not can_edit_post(request.user, post):
        raise PermissionDenied
    initial = {}
    if not pk and media_event is None and request.GET.get('event', '').isdigit():
        initial['event'] = Event.objects.filter(pk=request.GET['event']).first()
    if request.method == 'POST':
        # Reject oversize uploads before image decoding. Individual files are also bounded.
        try:
            if int(request.META.get('CONTENT_LENGTH') or 0) > 13 * 1024 * 1024:
                return HttpResponse('Запит занадто великий.', status=413)
        except ValueError:
            return HttpResponse(status=400)
        form = ParliamentPostForm(request.POST, request.FILES, instance=post, media_event=media_event)
        if form.is_valid():
            with transaction.atomic():
                if pk:
                    current = get_object_or_404(ParliamentPost.objects.select_for_update(), pk=pk)
                    if not can_edit_post(request.user, current):
                        raise PermissionDenied
                    if current.revision != form.cleaned_data['revision']:
                        messages.error(request, 'Публікацію вже змінено. Перевірте актуальну версію.')
                        return redirect('ideas:feed_edit', pk=pk)
                    post.revision = current.revision + 1
                else:
                    # Serialise new posts by the same author and limit accidental flooding.
                    User.objects.select_for_update().get(pk=request.user.pk)
                    if ParliamentPost.objects.filter(author=request.user, created_at__gte=timezone.now()-timedelta(days=1)).count() >= 10:
                        messages.error(request, 'До 10 нових публікацій на добу. Спробуйте пізніше.')
                        return redirect('ideas:feed_manage')
                post = form.save(commit=False)
                if media_event is not None:
                    locked_event = Event.objects.select_for_update().filter(pk=media_event.pk).first()
                    if locked_event is None:
                        messages.error(request, 'Цю подію вже видалено.')
                        return redirect('ideas:events')
                    post.event = locked_event
                post.status = ParliamentPost.Status.PENDING
                post.review_note = ''
                post.reviewed_by = None
                post.published_at = None
                post.save()
                if form.prepared_photos or form.cleaned_data.get('remove_photos'):
                    post.photos.all().delete()
                    ParliamentPhoto.objects.bulk_create([
                        ParliamentPhoto(post=post, data=data, width=width, height=height)
                        for data, width, height in form.prepared_photos
                    ])
                audit(request.user, 'feed_edit' if pk else 'feed_create', post.pk)
            messages.success(request, 'Публікацію надіслано на модерацію.')
            return redirect('ideas:feed_detail', pk=post.pk)
    else:
        form = ParliamentPostForm(instance=post, initial=initial, media_event=media_event)
    return render(request, 'ideas/feed_form.html', {'form': form, 'post': post, 'media_event': media_event})


@login_required
@require_POST
def feed_review(request, pk):
    if not can_review_feed(request.user):
        raise PermissionDenied
    with transaction.atomic():
        post = get_object_or_404(ParliamentPost.objects.select_for_update(), pk=pk)
        if post.author_id == request.user.pk:
            raise PermissionDenied
        if str(post.revision) != request.POST.get('revision'):
            messages.error(request, 'Публікацію вже змінено. Перегляньте її повторно.')
            return redirect('ideas:feed_detail', pk=pk)
        action = request.POST.get('action')
        note = request.POST.get('note', '').strip()
        if action == 'approve' and post.status == ParliamentPost.Status.PENDING and request.POST.get('checked') == 'on':
            post.status = ParliamentPost.Status.PUBLISHED
            post.published_at = timezone.now()
            post.review_note = ''
        elif action == 'reject' and post.status in (ParliamentPost.Status.PENDING, ParliamentPost.Status.PUBLISHED) and 0 < len(note) <= 500:
            post.status = ParliamentPost.Status.REJECTED
            post.published_at = None
            post.review_note = note
        else:
            messages.error(request, 'Перевірте дію, підтвердження або причину відхилення.')
            return redirect('ideas:feed_detail', pk=pk)
        post.reviewed_by = request.user
        post.revision += 1
        post.save()
        audit(request.user, 'feed_' + action, pk)
    messages.success(request, 'Статус публікації оновлено.')
    return redirect('ideas:feed_detail', pk=pk)


@login_required
@require_POST
def feed_delete(request, pk):
    with transaction.atomic():
        post = get_object_or_404(ParliamentPost.objects.select_for_update(), pk=pk)
        if not (can_edit_post(request.user, post) or can_review_feed(request.user)):
            raise PermissionDenied
        if str(post.revision) != request.POST.get('revision') or request.POST.get('confirm') != 'on':
            messages.error(request, 'Підтвердьте видалення актуальної версії.')
            return redirect('ideas:feed_detail', pk=pk)
        post.delete()
        audit(request.user, 'feed_delete', pk)
    messages.success(request, 'Публікацію та її фотографії видалено.')
    return redirect('ideas:feed_manage')
