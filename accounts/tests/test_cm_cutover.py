"""cm_cutover: opt-outs from the test account carried over, then production provisioned."""
from io import StringIO
from unittest import mock

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings

from accounts.models import Profile, Subscriber
from accounts.tests.test_alerts import make_user
from accounts.tests.test_cm_provision import FakeSetupClient
from core import cm_lists
from core.campaign_monitor import CampaignMonitorError
from core.models import CampaignMonitorResource

MODULE = "accounts.management.commands.cm_cutover"


class OldAccount(FakeSetupClient):
    """The test account: a newsletter list and an alerts list, each with its own opt-outs."""

    def __init__(self, news=(), alerts=(), broken=False):
        super().__init__(lists={cm_lists.TITLES[cm_lists.NEWSLETTER]: "old-news",
                                cm_lists.TITLES[cm_lists.ALERTS]: "old-alerts"})
        self.by_list = {"old-news": list(news), "old-alerts": list(alerts)}
        self.broken = broken

    def all_unsubscribed(self, list_id):
        if self.broken:
            raise CampaignMonitorError("down", status=500)
        return iter(self.by_list[list_id])


def run(old, new, *extra):
    def factory(key=None, client=None):
        return old if key == "OLD" else new
    out = StringIO()
    with mock.patch(f"{MODULE}.CampaignMonitorClient", side_effect=factory), \
            mock.patch("accounts.cm_sync.sync_profile", return_value=True) as profiles, \
            mock.patch("accounts.cm_sync.sync_subscriber", return_value=True) as subs:
        call_command("cm_cutover", "--old-key", "OLD", "--old-client", "oc", *extra, stdout=out)
    run.pushed = (profiles.call_count, subs.call_count)
    return out.getvalue()


@override_settings(CM_API_KEY="NEW", CM_CLIENT_ID="nc", CAMPAIGN_DELIVERY="cm",
                   SITE_URL="http://localhost:8000")
class CutoverTests(TestCase):
    def setUp(self):
        cm_lists.remember(cm_lists.NEWSLETTER, "old-news")
        cm_lists.remember(cm_lists.ALERTS, "old-alerts")
        self.gone = make_user("gone@example.com", topics=["migration"])
        self.stays = make_user("stays@example.com", topics=["migration"])
        self.sub = Subscriber.objects.create(email="sub@example.com", weekly=True, monthly=True)

    def test_optouts_are_applied_and_new_list_ids_replace_the_old(self):
        old = OldAccount(news=["Gone@Example.com", "sub@example.com"], alerts=["gone@example.com"])
        new = FakeSetupClient()
        run(old, new)
        self.gone.profile.refresh_from_db()
        self.stays.profile.refresh_from_db()
        self.sub.refresh_from_db()
        self.assertEqual(self.gone.profile.newsletter_frequency, Profile.NewsletterFrequency.OFF)
        self.assertEqual(self.gone.profile.alert_topics, [])
        self.assertNotEqual(self.stays.profile.newsletter_frequency, Profile.NewsletterFrequency.OFF)
        self.assertEqual(self.stays.profile.alert_topics, ["migration"])
        self.assertFalse(self.sub.weekly or self.sub.monthly)
        self.assertEqual(cm_lists.stored(cm_lists.NEWSLETTER), new.lists_by_name[
            cm_lists.TITLES[cm_lists.NEWSLETTER]])
        self.assertNotEqual(cm_lists.stored(cm_lists.NEWSLETTER), "old-news")
        self.assertEqual(old.created, [])
        self.assertEqual(run.pushed, (2, 1))

    def test_dry_run_changes_nothing(self):
        old = OldAccount(news=["gone@example.com"])
        new = FakeSetupClient()
        output = run(old, new, "--dry-run")
        self.assertIn("Dry run", output)
        self.gone.profile.refresh_from_db()
        self.assertNotEqual(self.gone.profile.newsletter_frequency, Profile.NewsletterFrequency.OFF)
        self.assertEqual(cm_lists.stored(cm_lists.NEWSLETTER), "old-news")
        self.assertEqual(new.created, [])

    def test_an_unreadable_old_account_changes_nothing(self):
        with self.assertRaises(CommandError):
            run(OldAccount(broken=True), FakeSetupClient())
        self.assertEqual(cm_lists.stored(cm_lists.NEWSLETTER), "old-news")
        self.assertEqual(CampaignMonitorResource.objects.filter(key=cm_lists.ALERTS).count(), 1)

    def test_refuses_when_the_key_has_not_been_switched(self):
        with override_settings(CM_API_KEY="OLD"), self.assertRaises(CommandError):
            run(OldAccount(), FakeSetupClient())
