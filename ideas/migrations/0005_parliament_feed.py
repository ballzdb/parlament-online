from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ('ideas', '0004_moderation_and_event_archive'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [
        migrations.CreateModel(
            name='ParliamentPost',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('kind', models.CharField(choices=[('news', 'Новина'), ('report', 'Звіт'), ('announcement', 'Оголошення')], default='news', max_length=20)),
                ('title', models.CharField(max_length=150)),
                ('body', models.TextField(max_length=4000)),
                ('video_url', models.URLField(blank=True, max_length=500)),
                ('link_url', models.URLField(blank=True, max_length=500)),
                ('status', models.CharField(choices=[('pending', 'На модерації'), ('published', 'Опубліковано'), ('rejected', 'Потребує змін')], db_index=True, default='pending', max_length=20)),
                ('revision', models.PositiveIntegerField(default=1)),
                ('review_note', models.TextField(blank=True, max_length=500)),
                ('published_at', models.DateTimeField(blank=True, null=True)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('author', models.ForeignKey(null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='parliament_posts', to=settings.AUTH_USER_MODEL)),
                ('event', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='parliament_posts', to='ideas.event')),
                ('reviewed_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='reviewed_parliament_posts', to=settings.AUTH_USER_MODEL)),
            ],
            options={'ordering': ['-published_at', '-pk']},
        ),
        migrations.CreateModel(
            name='ParliamentPhoto',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('data', models.BinaryField(editable=False)),
                ('width', models.PositiveIntegerField()),
                ('height', models.PositiveIntegerField()),
                ('post', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='photos', to='ideas.parliamentpost')),
            ],
            options={'ordering': ['pk']},
        ),
    ]
