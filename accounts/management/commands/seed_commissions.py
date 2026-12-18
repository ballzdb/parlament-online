from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Legacy deployment compatibility (no data is created)."

    def handle(self, *args, **options):
        self.stdout.write("No initial groups required.")
