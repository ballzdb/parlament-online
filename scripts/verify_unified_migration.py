"""CI-only forward migration check on a brand-new synthetic database."""
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')

import django
django.setup()

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone

if os.environ.get('VERIFY_SYNTHETIC_MIGRATION') != '1' or connection.introspection.table_names():
    raise SystemExit('Migration verification requires an empty, explicitly authorised synthetic database.')

executor = MigrationExecutor(connection)
latest = executor.loader.graph.leaf_nodes()
previous = {'accounts': '0012_restore_primary_administrator',
            'ideas': '0005_parliament_feed', 'kanban': '0004_task_activity'}
targets = [(app, previous.get(app, name)) for app, name in latest]
executor.migrate(targets)
old = executor.loader.project_state(targets).apps
User = old.get_model('accounts', 'User')
Group = old.get_model('accounts', 'Commission')
Membership = old.get_model('accounts', 'CommissionMember')
Idea = old.get_model('ideas', 'Idea')
IdeaVote = old.get_model('ideas', 'IdeaVote')
Event = old.get_model('ideas', 'Event')
Card = old.get_model('kanban', 'KanbanCard')
Comment = old.get_model('kanban', 'TaskComment')
Activity = old.get_model('kanban', 'TaskActivity')
now = timezone.now()
user = User.objects.create(email='synthetic-migration@example.test', password='!', is_active=True,
                           email_verified_at=now, role='commission_head', additional_roles=['student', 'member'])
group = Group.objects.create(name='Legacy synthetic group', slug='legacy-synthetic', is_hidden=True)
Membership.objects.create(user=user, commission=group, is_head=True)
idea = Idea.objects.create(title='Existing synthetic idea', body='Existing body', author=user, commission=group, assigned_moderator=user)
vote = IdeaVote.objects.create(idea=idea, user=user)
event = Event.objects.create(title='Existing synthetic event', starts_at=now, source_idea=idea, created_by=user)
card = Card.objects.create(title='Existing synthetic task', commission=group, created_by=user, assignee=user)
comment = Comment.objects.create(card=card, author=user, body='Existing comment')
activity = Activity.objects.create(card=card, actor=user, action='created', description='Existing history')

executor = MigrationExecutor(connection)
executor.migrate(latest)
new = executor.loader.project_state(latest).apps
for model, obj, app in [(User,user,'accounts'),(Idea,idea,'ideas'),(IdeaVote,vote,'ideas'),
                        (Event,event,'ideas'),(Card,card,'kanban'),(Comment,comment,'kanban'),(Activity,activity,'kanban')]:
    assert new.get_model(app, model.__name__).objects.filter(pk=obj.pk).exists()
assert new.get_model('accounts','User').objects.get(pk=user.pk).role == 'member'
assert new.get_model('accounts','User').objects.get(pk=user.pk).additional_roles == ['student']
assert new.get_model('ideas','Idea').objects.get(pk=idea.pk).assigned_moderator_id is None
assert new.get_model('kanban','KanbanCard').objects.get(pk=card.pk).assignee_id == user.pk
assert not {'accounts_commission','accounts_commissionmember'}.intersection(connection.introspection.table_names())
print('Forward migration verified: existing users, idea, vote, event, task, assignment, comment and activity preserved.')
