"""Download tender documents that collection has not fetched yet.

A collection run caps how many files it downloads so one run cannot block on
a tender with hundreds of attachments. This command drains the remainder, and
is the natural thing to schedule alongside collection.

    python manage.py download_documents [--limit N] [--tender ID] [--retry-failed]
"""
from __future__ import annotations

from django.core.management.base import BaseCommand

from apps.tenders.models import TenderDocument
from apps.tenders.services import download_document


class Command(BaseCommand):
    help = "Download tender documents that have not been stored yet."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=500)
        parser.add_argument("--tender", type=int, help="Restrict to one tender id.")
        parser.add_argument(
            "--retry-failed",
            action="store_true",
            help="Also retry documents whose previous download failed.",
        )

    def handle(self, *args, **options):
        pending = TenderDocument.objects.filter(is_downloaded=False)
        if not options["retry_failed"]:
            pending = pending.filter(download_error="")
        if options["tender"]:
            pending = pending.filter(tender_id=options["tender"])
        pending = pending.order_by("tender_id", "pk")[: options["limit"]]

        stored = duplicates = failed = 0
        for document in pending:
            url = document.url
            if download_document(document):
                stored += 1
            elif TenderDocument.objects.filter(pk=document.pk).exists():
                failed += 1
                self.stdout.write(self.style.WARNING(f"  failed: {url[:80]}"))
            else:
                duplicates += 1  # dropped as a byte-identical copy

        self.stdout.write(
            self.style.SUCCESS(
                f"Stored {stored}, dropped {duplicates} duplicate(s), {failed} failed."
            )
        )
        remaining = TenderDocument.objects.filter(
            is_downloaded=False, download_error=""
        ).count()
        self.stdout.write(f"Still pending: {remaining}")
