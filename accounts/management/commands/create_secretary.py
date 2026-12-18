from __future__ import annotations

from django.core.management.base import BaseCommand, CommandError
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError

from accounts.models import User


class Command(BaseCommand):
    help = 'Create the initial secretary account.'

    def add_arguments(self, parser):
        parser.add_argument('--email', default='secretary@parlament-online.local')
        parser.add_argument('--password', required=True)
        parser.add_argument('--name', default='Секретар')

    def handle(self, *args, **options):
        email = options['email'].strip().lower()
        password = options['password']
        try:
            validate_password(password, User(email=email, display_name=options['name']))
        except ValidationError as exc:
            raise CommandError('; '.join(exc.messages)) from exc
        user, created = User.objects.get_or_create(
            email=email,
            defaults={
                'display_name': options['name'],
                'role': User.Role.SECRETARY,
                'is_active': True,
            },
        )
        if created:
            user.set_password(password)
            user.save(update_fields=['password'])
        self.stdout.write(self.style.SUCCESS(f'Secretary ready: {user.email}'))
