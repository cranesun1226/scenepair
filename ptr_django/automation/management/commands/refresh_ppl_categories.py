from django.core.management.base import BaseCommand, CommandError

from automation.ppl_projection import refresh_categories


class Command(BaseCommand):
    help = "Rebuild changed PPL category projections without changing source or publication state."

    def add_arguments(self, parser):
        parser.add_argument("--batch-size", type=int, default=250)

    def handle(self, *args, **options):
        if options["batch_size"] < 1:
            raise CommandError("batch-size must be positive")
        count = refresh_categories(batch_size=options["batch_size"])
        self.stdout.write(f"Refreshed {count} PPL category projections.")
