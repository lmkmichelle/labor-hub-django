"""One-time move from the Campaign Monitor TEST account to the production account.

    # with CM_API_KEY / CM_CLIENT_ID already set to the PRODUCTION values:
    python manage.py cm_cutover --old-key TESTKEY --old-client TESTCLIENT --dry-run
    python manage.py cm_cutover --old-key TESTKEY --old-client TESTCLIENT

1. Reads who unsubscribed from the test account's newsletter and alerts lists (read
   only; nothing is written there) and switches those people off in our database, so
   the push in step 3 can never re-add someone who opted out.
2. Forgets the stored list ids (they belong to the test account) and runs the same
   provisioning as ``cm_setup`` against the production account.
3. Pushes every member and confirmed subscriber (``cm_sync --force``).

Safe to re-run: if the old account cannot be read, nothing changes.
"""
from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError

from accounts.cm_provision import ensure_resources
from accounts.models import Profile, Subscriber
from core import cm_lists
from core.campaign_monitor import CampaignMonitorClient, CampaignMonitorError
from core.models import CampaignMonitorResource


def _unsubscribed_from(old, key):
    """Lowercased emails that unsubscribed from the old account's list for ``key``."""
    list_id = {e["Name"]: e["ListID"] for e in old.lists()}.get(cm_lists.TITLES[key])
    return {e.lower() for e in old.all_unsubscribed(list_id)} if list_id else set()


class Command(BaseCommand):
    help = "Move Campaign Monitor from the test account to the production account."

    def add_arguments(self, parser):
        parser.add_argument("--old-key", required=True, help="API key of the TEST account.")
        parser.add_argument("--old-client", required=True, help="Client ID of the TEST account.")
        parser.add_argument("--dry-run", action="store_true",
                            help="Report what would change; write nothing anywhere.")

    def handle(self, *args, **options):
        if not (settings.CM_API_KEY and settings.CM_CLIENT_ID):
            raise CommandError("Set CM_API_KEY and CM_CLIENT_ID to the production values first.")
        if options["old_key"] == settings.CM_API_KEY:
            raise CommandError("--old-key is the same as CM_API_KEY: nothing to move.")
        try:
            old = CampaignMonitorClient(options["old_key"], options["old_client"])
            news = _unsubscribed_from(old, cm_lists.NEWSLETTER)
            alerts = _unsubscribed_from(old, cm_lists.ALERTS)
        except CampaignMonitorError as exc:
            raise CommandError(f"Could not read the old account (nothing changed): {exc}") from exc

        news_people = Profile.objects.filter(user__email__in=news).exclude(
            newsletter_frequency=Profile.NewsletterFrequency.OFF)
        alert_people = Profile.objects.filter(user__email__in=alerts)
        news_subs = Subscriber.objects.filter(email__in=news)
        self.stdout.write(
            f"Unsubscribed in the old account: {len(news)} newsletter, {len(alerts)} alerts. "
            f"Matching here: {news_people.count()} member(s) and {news_subs.count()} subscriber(s) "
            f"for the newsletter, {alert_people.count()} member(s) for alerts.")
        if options["dry_run"]:
            self.stdout.write("Dry run: nothing changed.")
            return

        # update(): CM already knows, so don't echo it back through the signal.
        news_people.update(newsletter_frequency=Profile.NewsletterFrequency.OFF)
        news_subs.update(weekly=False, monthly=False)
        alert_people.update(alert_topics=[], alert_countries=[], alert_universities=[])

        CampaignMonitorResource.objects.filter(
            key__in=[cm_lists.NEWSLETTER, cm_lists.ALERTS]).delete()
        try:
            ids = ensure_resources(CampaignMonitorClient(), say=self.stdout.write)
        except CampaignMonitorError as exc:
            raise CommandError(f"Production account setup failed (re-run to retry): {exc}") from exc
        self.stdout.write(self.style.SUCCESS(
            "Set up: " + ", ".join(f"{k} list {v}" for k, v in ids.items())))
        call_command("cm_sync", "--force", stdout=self.stdout)
