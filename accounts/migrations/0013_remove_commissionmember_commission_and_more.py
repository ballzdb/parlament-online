"""Retire the grouping system without deleting any ideas, tasks, or users."""
from django.db import migrations, models


def migrate_legacy_roles(apps, schema_editor):
    User = apps.get_model('accounts', 'User')
    Idea = apps.get_model('ideas', 'Idea')
    AuditLog = apps.get_model('accounts', 'AuditLog')
    alias = schema_editor.connection.alias
    for user in User.objects.using(alias).all().iterator():
        extra = user.additional_roles if isinstance(user.additional_roles, list) else []
        old_roles = [user.role, *extra]
        if 'commission_head' not in old_roles:
            continue
        new_roles = list(dict.fromkeys('member' if role == 'commission_head' else role for role in old_roles))
        User.objects.using(alias).filter(pk=user.pk).update(role=new_roles[0], additional_roles=new_roles[1:])
        if not {'moderator', 'secretary'}.intersection(new_roles):
            Idea.objects.using(alias).filter(assigned_moderator_id=user.pk).update(assigned_moderator=None)
        AuditLog.objects.using(alias).create(
            user_id=user.pk, email=user.email, action='legacy_role_migrated',
            details='Retired role replaced by parliamentarian; other permissions unchanged.',
        )


class Migration(migrations.Migration):
    dependencies = [
        ('accounts', '0012_restore_primary_administrator'),
        ('ideas', '0006_remove_idea_commission'),
        ('kanban', '0005_remove_kanbancard_commission'),
    ]
    operations = [
        migrations.RunPython(migrate_legacy_roles),
        migrations.AlterField(
            model_name='user',
            name='role',
            field=models.CharField(choices=[('student', 'Студент'), ('member', 'Парламентарій'), ('moderator', 'Модератор'), ('secretary', 'Секретар')], default='student', max_length=20),
        ),
        # Both referencing fields have already been removed, so deleting these
        # obsolete grouping tables cannot cascade to ideas or tasks.
        migrations.DeleteModel(name='CommissionMember'),
        migrations.DeleteModel(name='Commission'),
    ]
