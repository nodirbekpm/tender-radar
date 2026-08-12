"""Backfill document hashes and remove byte-identical duplicates.

EIS republishes the whole document set with every amendment, so a tender can
end up holding several copies of the same file under different URLs. This
command hashes what is already stored and keeps one copy of each.

    python manage.py dedupe_documents [--dry-run]
"""
from __future__ import annotations

import hashlib

from django.core.management.base import BaseCommand

from apps.tenders.models import TenderDocument


class Command(BaseCommand):
    help = "Hash stored documents and delete byte-identical duplicates."

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run", action="store_true", help="Report only, change nothing."
        )

    def handle(self, *args, **options):
        dry_run = options["dry_run"]

        hashed = 0
        for document in TenderDocument.objects.filter(
            is_downloaded=True, content_hash=""
        ).iterator():
            try:
                with document.file.open("rb") as fh:
                    digest = hashlib.sha256(fh.read()).hexdigest()
            except (OSError, ValueError) as exc:
                self.stdout.write(self.style.WARNING(f"  unreadable #{document.pk}: {exc}"))
                continue
            if not dry_run:
                document.content_hash = digest
                document.save(update_fields=["content_hash"])
            hashed += 1
        self.stdout.write(f"Hashed {hashed} document(s).")

        removed = 0
        tender_ids = (
            TenderDocument.objects.filter(is_downloaded=True)
            .values_list("tender_id", flat=True)
            .distinct()
        )
        for tender_id in tender_ids:
            seen: set[str] = set()
            documents = TenderDocument.objects.filter(
                tender_id=tender_id, is_downloaded=True
            ).exclude(content_hash="").order_by("pk")
            for document in documents:
                if document.content_hash in seen:
                    self.stdout.write(f"  duplicate: {document.title[:60]}")
                    if not dry_run:
                        document.file.delete(save=False)
                        document.delete()
                    removed += 1
                else:
                    seen.add(document.content_hash)

        verb = "Would remove" if dry_run else "Removed"
        self.stdout.write(self.style.SUCCESS(f"{verb} {removed} duplicate document(s)."))
