"""Idempotent demo seeder.

Creates:
  * Source rows for EIS + every registered commercial adapter.
  * An admin superuser and a demo user (demo sees ONLY EIS).
  * The hourly Celery-beat periodic task.
  * Tenders: a live EIS fetch first; if that yields nothing (offline), it
    falls back to bundled real-shaped samples so the demo is never empty.

Passwords come from DJANGO_SUPERUSER_PASSWORD and DEMO_USER_PASSWORD. When
those are unset a random password is generated and printed once — no
credential is stored in this repository.

Safe to run repeatedly.
"""
from __future__ import annotations

import os
import secrets

from django.conf import settings
from django.contrib.auth.models import User
from django.core.management.base import BaseCommand
from django.db import transaction

from apps.sources.adapters import registered_keys, get_adapter
from apps.sources.adapters.sample_data import sample_tenders_for
from apps.sources.models import Source, UserSourcePermission
from apps.tenders.services import collect_from_source, upsert_tender

# Friendly display names for known adapter keys.
SOURCE_NAMES = {
    "eis": "ЕИС (zakupki.gov.ru)",
    "sberbank_ast": "Sberbank-AST",
    "rts_tender": "RTS-tender",
    "b2b_center": "B2B-Center",
    "fabrikant": "Fabrikant",
    "otc": "OTC.ru",
}


class Command(BaseCommand):
    help = "Seed demo data: sources, users, permissions, periodic task, tenders."

    # Passwords set during this run, reported at the end (None = left alone).
    _admin_password: str | None = None
    _demo_password: str | None = None

    def handle(self, *args, **options):
        self.stdout.write("Seeding sources ...")
        sources = self._seed_sources()

        self.stdout.write("Seeding users & permissions ...")
        admin, demo = self._seed_users(sources["eis"])

        self.stdout.write("Setting up periodic collection task ...")
        self._seed_periodic_task()

        self.stdout.write("Collecting tenders from all sources ...")
        self._seed_tenders(sources)

        self.stdout.write(self.style.SUCCESS("Demo seed complete."))
        self._report_credentials(admin, demo)

    def _report_credentials(self, admin: User, demo: User) -> None:
        """Print the credentials this run actually set.

        Passwords are generated unless supplied through the environment, and
        they are shown here only — nothing is written to the repository.
        """
        self.stdout.write("")
        self.stdout.write(self.style.MIGRATE_HEADING("Accounts"))
        for user, password, note in (
            (admin, self._admin_password, "all sources, admin panel"),
            (demo, self._demo_password, "EIS only"),
        ):
            if password:
                self.stdout.write(f"  {user.username} / {password}   ({note})")
            else:
                self.stdout.write(
                    f"  {user.username}   (existing account, password unchanged; {note})"
                )
        if self._admin_password or self._demo_password:
            self.stdout.write(
                self.style.WARNING(
                    "  Store these now — they are not saved anywhere. Set "
                    "DJANGO_SUPERUSER_PASSWORD / DEMO_USER_PASSWORD to choose them."
                )
            )

    # ------------------------------------------------------------------ #

    def _seed_sources(self) -> dict[str, Source]:
        created: dict[str, Source] = {}
        for key in registered_keys():
            adapter_cls = get_adapter(key)
            source, _ = Source.objects.update_or_create(
                code=key,
                defaults={
                    "name": SOURCE_NAMES.get(key, adapter_cls.label or key),
                    "adapter_key": key,
                    "is_enabled": True,
                    "website_url": "https://zakupki.gov.ru" if key == "eis" else "",
                },
            )
            created[key] = source
        return created

    def _seed_users(self, eis: Source) -> tuple[User, User]:
        admin_username = os.environ.get("DJANGO_SUPERUSER_USERNAME", "admin")

        admin, self._admin_password = self._ensure_user(
            admin_username,
            os.environ.get("DJANGO_SUPERUSER_PASSWORD", ""),
            is_staff=True,
            is_superuser=True,
            email="admin@example.local",
        )
        demo, self._demo_password = self._ensure_user(
            "demo",
            os.environ.get("DEMO_USER_PASSWORD", ""),
            is_staff=False,
            is_superuser=False,
            email="demo@example.local",
        )

        # Demo user sees ONLY EIS.
        UserSourcePermission.objects.update_or_create(
            user=demo, source=eis, defaults={"can_view": True, "granted_by": admin}
        )
        return admin, demo

    @staticmethod
    def _ensure_user(username: str, password: str, **defaults) -> tuple[User, str | None]:
        """Create the account if missing and return the password to report.

        A password is set when the account is created, or when one was given
        explicitly through the environment. For an account that already exists
        and no password was supplied, the stored password is left alone and
        ``None`` is returned so the command does not print a credential that
        would not actually work.
        """
        user, created = User.objects.get_or_create(username=username, defaults=defaults)
        if not created and not password:
            return user, None

        password = password or secrets.token_urlsafe(12)
        user.set_password(password)
        user.save()
        return user, password

    def _seed_periodic_task(self):
        from django_celery_beat.models import CrontabSchedule, PeriodicTask

        schedule, _ = CrontabSchedule.objects.get_or_create(
            minute=settings.TENDER_FETCH_CRON_MINUTE,
            hour=settings.TENDER_FETCH_CRON_HOUR,
            day_of_week="*",
            day_of_month="*",
            month_of_year="*",
        )
        PeriodicTask.objects.update_or_create(
            name="Collect all sources (hourly)",
            defaults={
                "crontab": schedule,
                "task": "tenders.collect_all_sources",
                "enabled": True,
            },
        )

        # Collection caps its downloads, so drain the backlog in between runs.
        documents_schedule, _ = CrontabSchedule.objects.get_or_create(
            minute="*/15", hour="*", day_of_week="*", day_of_month="*", month_of_year="*"
        )
        PeriodicTask.objects.update_or_create(
            name="Download pending documents (every 15 min)",
            defaults={
                "crontab": documents_schedule,
                "task": "tenders.download_pending_documents",
                "enabled": True,
            },
        )

    def _seed_tenders(self, sources: dict[str, Source]):
        for code, source in sources.items():
            if code == "eis":
                # EIS has a live public feed — try it first.
                result = collect_from_source(source, limit=settings.TENDER_FETCH_PAGE_SIZE)
                if result.ok and result.fetched > 0:
                    self.stdout.write(self.style.SUCCESS(
                        f"  [eis] live fetch: {result.created} new, {result.updated} updated."
                    ))
                    continue
                self.stdout.write(self.style.WARNING(
                    "  [eis] live fetch returned nothing — loading sample tenders."
                ))
            # Commercial ETPs (and EIS offline fallback): load curated samples.
            self._load_samples(code, source)

    def _load_samples(self, code: str, source: Source):
        items = sample_tenders_for(code)
        if not items:
            return
        with transaction.atomic():
            count = sum(1 for item in items if upsert_tender(source, item))
        self.stdout.write(self.style.SUCCESS(f"  [{code}] loaded {count} sample tenders."))
