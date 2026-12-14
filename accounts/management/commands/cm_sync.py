"""Reconcile every member's Campaign Monitor list membership with the database.

Preference saves sync immediately (accounts.signals); this nightly pass retries
anything that failed while CM was unreachable, picks up deactivated students, and
is the one-time backfill when CM is first enabled. Idempotent -- unchanged
members cost no API call unless ``--force``.
"""
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from accounts import cm_sync
from accounts.models import Profile, Subscriber
from core import cm_lists


class Command(BaseCommand):
    help = "Reconcile Campaign Monitor subscribers with member preferences."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true",
                            help="Report how many members would be synced; call nothing.")
        parser.add_argument("--if-configured", action="store_true",
                            help="Exit quietly when Campaign Monitor isn't configured (for cron).")
        parser.add_argument("--force", action="store_true",
                            help="Re-push every member even if already in sync.")

    def handle(self, *args, **options):
        if settings.CAMPAIGN_DELIVERY != "cm" or not cm_lists.provisioned():
            if options["if_configured"]:
                return
            raise CommandError(
                "Campaign Monitor is not set up (set CM_API_KEY and CM_CLIENT_ID, run cm_setup).")
        synced = skipped = 0
        for profile in Profile.objects.select_related("user").iterator():
            stale = profile.cm_synced_state != cm_sync.state_hash(cm_sync.desired_state(profile))
            if not (stale or options["force"]):
                skipped += 1
                continue
            if options["dry_run"] or cm_sync.sync_profile(profile, force=options["force"]):
                synced += 1
            else:
                skipped += 1
        for sub in Subscriber.objects.iterator():
            stale = sub.cm_synced_state != cm_sync.state_hash(cm_sync.subscriber_state(sub))
            if not (stale or options["force"]):
                skipped += 1
            elif options["dry_run"] or cm_sync.sync_subscriber(sub, force=options["force"]):
                synced += 1
            else:
                skipped += 1
        verb = "would sync" if options["dry_run"] else "synced"
        self.stdout.write(self.style.SUCCESS(f"cm_sync: {verb} {synced}, unchanged/failed {skipped}."))
