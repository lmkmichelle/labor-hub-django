"""Newsletter sign-up for people without an account (accounts.Subscriber)."""
import json

from django.core import mail
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts import cm_sync
from accounts.models import CustomUser, Subscriber
from accounts.tests.test_campaign_monitor import CM, FakeClient
from accounts.tests.test_alerts import make_user


class SignupTests(TestCase):
    def setUp(self):
        cache.clear()
        self.url = reverse("newsletter_subscribe")

    def post(self, **data):
        payload = {"name": "Sam Student", "email": "Sam@Example.org", "weekly": "on"}
        payload.update(data)
        return self.client.post(self.url, payload)

    def token_url(self):
        body = mail.outbox[0].body
        return next(w for w in body.split() if "/newsletter/confirm/" in w)

    def test_page_shows_the_form(self):
        self.assertContains(self.client.get(self.url), "Not a member? Sign up")

    def test_signup_emails_a_confirm_link_and_stores_nothing_yet(self):
        response = self.post()
        self.assertContains(response, "Check your email")
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["sam@example.org"])
        self.assertFalse(Subscriber.objects.exists())

    def test_needs_at_least_one_newsletter(self):
        response = self.post(weekly="")
        self.assertContains(response, "Choose the weekly newsletter")
        self.assertEqual(mail.outbox, [])

    def test_honeypot_looks_like_success_but_sends_nothing(self):
        self.assertContains(self.post(website="http://spam"), "Check your email")
        self.assertEqual(mail.outbox, [])

    def test_a_second_request_for_the_same_address_is_not_emailed_again(self):
        self.post()
        self.post()
        self.assertEqual(len(mail.outbox), 1)

    def test_a_member_is_pointed_to_settings_and_nothing_is_created(self):
        make_user(email="sam@example.org")
        self.assertContains(self.post(), "Check your email")
        self.assertNotIn("/newsletter/confirm/", mail.outbox[0].body)
        self.assertIn("/settings/", mail.outbox[0].body)
        self.assertFalse(Subscriber.objects.exists())

    def test_opening_the_link_does_not_subscribe_only_the_button_does(self):
        self.post(monthly="on")
        link = self.token_url()
        page = self.client.get(link)
        self.assertContains(page, "Yes, subscribe me")
        self.assertFalse(Subscriber.objects.exists())
        self.assertContains(self.client.post(link), "You are subscribed")
        sub = Subscriber.objects.get()
        self.assertEqual((sub.email, sub.name, sub.weekly, sub.monthly),
                         ("sam@example.org", "Sam Student", True, True))
        self.assertEqual(sub.frequency, "weekly,monthly")

    def test_confirming_again_updates_the_same_subscriber(self):
        self.post()
        link = self.token_url()
        self.client.post(link)
        cache.clear()
        mail.outbox.clear()
        self.post(weekly="", monthly="on")
        self.client.post(self.token_url())
        self.assertEqual(Subscriber.objects.count(), 1)
        self.assertEqual(Subscriber.objects.get().frequency, "monthly")

    def test_a_bad_link_is_refused(self):
        page = self.client.post(reverse("newsletter_confirm", kwargs={"token": "nope"}))
        self.assertContains(page, "Link expired or invalid")
        self.assertFalse(Subscriber.objects.exists())


@override_settings(**CM)
class SubscriberCampaignMonitorTests(TestCase):
    def test_both_boxes_push_a_combined_value_and_none_unsubscribes(self):
        sub = Subscriber.objects.create(email="a@example.org", name="A", weekly=True, monthly=True)
        client = FakeClient()
        with self.settings(CM_NEWSLETTER_LIST_ID="newsletter-list"):
            self.assertTrue(cm_sync.sync_subscriber(sub, client=client, force=True))
            sub.weekly = sub.monthly = False
            self.assertTrue(cm_sync.sync_subscriber(sub, client=client))
        names = [c[0] for c in client.calls]
        self.assertEqual(names, ["upsert", "unsubscribe"])
        self.assertEqual(client.calls[0][1][3], {cm_sync.NEWSLETTER_FIELD: "weekly,monthly"})

    def test_cm_unsubscribe_clears_both_boxes(self):
        sub = Subscriber.objects.create(email="a@example.org", name="A", weekly=True, monthly=True)
        payload = {"ListID": "newsletter-list",
                   "Events": [{"Type": "Deactivate", "EmailAddress": "A@Example.org"}]}
        response = self.client.post(reverse("cm_webhook", kwargs={"secret": "s3cret"}),
                                    json.dumps(payload), content_type="application/json")
        self.assertEqual(response.status_code, 204)
        sub.refresh_from_db()
        self.assertEqual((sub.weekly, sub.monthly), (False, False))


class SubscriberAdminTests(TestCase):
    def test_subscribers_are_listed_under_accounts(self):
        Subscriber.objects.create(email="a@example.org", name="Ann", weekly=True)
        admin = CustomUser.objects.create_superuser(email="root@example.org", password="x")
        self.client.force_login(admin)
        page = self.client.get(reverse("admin:accounts_subscriber_changelist"))
        self.assertContains(page, "a@example.org")
        self.assertContains(self.client.get(reverse("admin:index")), "Subscribers")
