from django.core.management.base import BaseCommand

from apps.core.tasks import sync_exchange_rates


class Command(BaseCommand):
    help = "Refresh currency exchange rates from the configured feed"

    def handle(self, *args, **opts):
        result = sync_exchange_rates()
        for line in result["updated"]:
            self.stdout.write(self.style.SUCCESS(f"updated {line}"))
        for line in result["skipped"]:
            self.stdout.write(self.style.WARNING(f"skipped {line}"))
