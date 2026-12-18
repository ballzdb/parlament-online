from __future__ import annotations

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render

from accounts.models import User
from app.permissions import requires_roles
from .forms import KanbanCardForm, TaskCommentForm, TaskCreateForm
from .models import KanbanCard, TaskActivity


PARLIAMENT_ROLES = (User.Role.MEMBER, User.Role.SECRETARY)


@login_required
@requires_roles(*PARLIAMENT_ROLES)
def board_list(request):
    cards = list(KanbanCard.objects.select_related('assignee', 'created_by').prefetch_related('comments').order_by('position', 'created_at', 'pk'))
    status_columns = [('todo', 'До виконання'), ('in_progress', 'У роботі'), ('done', 'Виконано')]
    columns = [
        {'key': key, 'label': label, 'cards': [card for card in cards if card.status == key]}
        for key, label in status_columns
    ]
    return render(request, 'kanban/board.html', {
        'columns': columns,
        'can_manage_tasks': request.user.is_authenticated and request.user.has_role(*PARLIAMENT_ROLES),
    })


@login_required
@requires_roles(*PARLIAMENT_ROLES)
def legacy_board(request, slug):
    return redirect('kanban:board')


@login_required
@requires_roles(*PARLIAMENT_ROLES)
def card_create(request):
    if request.method == 'POST':
        form = TaskCreateForm(request.POST)
        if form.is_valid():
            card = form.save(commit=False)
            card.created_by = request.user
            card.save()
            TaskActivity.objects.create(card=card, actor=request.user, action=TaskActivity.Action.CREATED, description='Завдання створено.')
            messages.success(request, 'Завдання додано до дошки.')
            return redirect('kanban:card_detail', pk=card.pk)
    else:
        form = TaskCreateForm()
    return render(request, 'kanban/card_create.html', {'form': form})


@login_required
@requires_roles(*PARLIAMENT_ROLES)
def card_detail(request, pk):
    card = get_object_or_404(
        KanbanCard.objects.select_related('assignee', 'created_by').prefetch_related('comments__author', 'activities__actor'),
        pk=pk,
    )
    can_manage_tasks = request.user.has_role(*PARLIAMENT_ROLES)
    if request.method == 'POST':
        if not can_manage_tasks:
            raise PermissionDenied
        form = TaskCommentForm(request.POST)
        if form.is_valid():
            comment = form.save(commit=False)
            comment.card = card
            comment.author = request.user
            comment.save()
            TaskActivity.objects.create(card=card, actor=request.user, action=TaskActivity.Action.COMMENTED, description='Додано коментар до завдання.')
            messages.success(request, 'Коментар додано.')
            return redirect('kanban:card_detail', pk=card.pk)
    else:
        form = TaskCommentForm()
    return render(request, 'kanban/card_detail.html', {
        'card': card,
        'comment_form': form,
        'can_manage_tasks': can_manage_tasks,
    })


@login_required
@requires_roles(*PARLIAMENT_ROLES)
def card_edit(request, pk):
    card = get_object_or_404(KanbanCard, pk=pk)
    if request.method == 'POST':
        form = KanbanCardForm(request.POST, instance=card)
        if form.is_valid():
            changed_labels = [form.fields[name].label for name in form.changed_data]
            form.save()
            if changed_labels:
                TaskActivity.objects.create(
                    card=card,
                    actor=request.user,
                    action=TaskActivity.Action.UPDATED,
                    description='Змінено: ' + ', '.join(changed_labels),
                )
            messages.success(request, 'Завдання оновлено.')
            return redirect('kanban:card_detail', pk=card.pk)
    else:
        form = KanbanCardForm(instance=card)
    return render(request, 'kanban/card_edit.html', {'form': form, 'card': card})
