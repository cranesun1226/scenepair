from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from growth.models import Visit


class Command(BaseCommand):
    help = "Delete anonymous visits older than 90 days and their recommendations. Export metrics first."

    def add_arguments(self, parser):
        parser.add_argument(
            "--execute",
            action="store_true",
            help="Delete records; default is a count-only preview.",
        )

    def handle(self, *args, **options):
        records = Visit.objects.filter(created_at__lt=timezone.now() - timedelta(days=90))
        count = records.count()
        if options["execute"]:
            records.delete()
            self.stdout.write(f"Deleted {count} visits and associated recommendations.")
        else:
            self.stdout.write(
                f"{count} visits older than 90 days. Use --execute to delete. Export metrics first."
            )
