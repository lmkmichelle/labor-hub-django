"""Transactional emails for the accounts app.

The "your application was approved"/"was not accepted" notifications sent when
an admin decides a :class:`~accounts.models.UserApplication`, plus the two
submission-time notifications: one to every staff member, and one to the
advisor a student named on their application.
"""
from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string
from django.urls import reverse

from core.email import attach_logo, cm_headers, default_reply_to


def _absolute_url(path):
    """Prefix a root-relative path with the configured public site URL."""
    return "{}{}".format(settings.SITE_URL.rstrip("/"), path)


def send_application_approved_email(user, fail_silently=True, returning=False):
    """Email an approved applicant that their account is active.

    Sends a plain-text + HTML message pointing at the sign-in page. Transport
    failures are swallowed by default so a mail outage cannot undo an approval
    that has already created the user account.
    """
    context = {
        "user": user,
        "login_url": _absolute_url(reverse("login")),
        "reset_url": _absolute_url(reverse("password_reset")),
        "returning": returning,
        "site_url": settings.SITE_URL.rstrip("/"),
    }
    subject = "Your Labor Hub application has been approved"
    text_body = render_to_string("emails/application_approved.txt", context)
    html_body = render_to_string("emails/application_approved.html", context)

    message = EmailMultiAlternatives(
        subject,
        text_body,
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=[user.email],
        reply_to=default_reply_to(),
        headers=cm_headers(),
    )
    message.attach_alternative(html_body, "text/html")
    attach_logo(message)
    message.send(fail_silently=fail_silently)


def send_application_rejected_email(application, fail_silently=True):
    """Email an applicant that their application was not accepted.

    Mirrors ``send_application_approved_email``: plain-text + HTML, no reason
    given by default (the reviewer may edit the message), and fails silently so a mail outage
    can't disrupt the review flow -- the decision is already saved.
    """
    from accounts.models import DEFAULT_REJECTION_MESSAGE
    context = {
        "application": application,
        "message": application.rejection_message or DEFAULT_REJECTION_MESSAGE,
        "site_url": settings.SITE_URL.rstrip("/"),
    }
    subject = "An update on your Labor Hub application"
    text_body = render_to_string("emails/application_rejected.txt", context)
    html_body = render_to_string("emails/application_rejected.html", context)

    message = EmailMultiAlternatives(
        subject,
        text_body,
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=[application.email],
        reply_to=default_reply_to(),
        headers=cm_headers(),
    )
    message.attach_alternative(html_body, "text/html")
    attach_logo(message)
    message.send(fail_silently=fail_silently)


def send_application_submitted_email(application, fail_silently=True, recipients=None,
                                     unanswered_advisor=False):
    """Tell the admins' shared inbox that a new application needs review.

    Goes to ``settings.ADMIN_NOTIFY_EMAIL`` (the shared EGA mailbox), not to each
    staff user. A student who named an advisor is skipped: that advisor approves
    them (see ``send_advisor_review_email``) and an admin need not act. A student
    with no advisor has no one else to approve them, so the admins are told.

    Modeled on ``core.views._send_contact_notification``: sent from
    ``DEFAULT_FROM_EMAIL`` with ``Reply-To`` set to the applicant, and failing
    silently so a mail outage can't 500 the applicant whose row is already saved.
    ``recipients`` overrides the setting (used by the send_test_emails preview).
    """
    from accounts.models import CustomUser

    if (application.role == CustomUser.Role.STUDENT and application.advisor_id
            and not unanswered_advisor):
        return
    if recipients is None:
        recipients = [
            addr.strip() for addr in settings.ADMIN_NOTIFY_EMAIL.split(",") if addr.strip()
        ]
    if not recipients:
        return

    role_label = application.get_role_display()
    review_url = _absolute_url(
        reverse("admin:accounts_userapplication_change", args=[application.pk])
    )
    context = {
        "application": application,
        "role_label": role_label,
        "unanswered_advisor": unanswered_advisor,
        "review_url": review_url,
        "site_url": settings.SITE_URL.rstrip("/"),
    }
    text_body = render_to_string("emails/application_submitted.txt", context)
    html_body = render_to_string("emails/application_submitted.html", context)

    message = EmailMultiAlternatives(
        subject=f"[Action Required] {'Advisor has not responded: ' if unanswered_advisor else 'New '}"
        f"{role_label} application: {application.first_name} {application.last_name}",
        body=text_body,
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=recipients,
        reply_to=[application.email],
        headers=cm_headers(),
    )
    message.attach_alternative(html_body, "text/html")
    attach_logo(message)
    message.send(fail_silently=fail_silently)


def send_advisor_review_email(application, fail_silently=True, reminder=False):
    """Tell the advisor a student named that they can review the application.

    Links to the on-site advisee review page, never the admin. No-op unless the
    application is a student application with an advisor attached.
    """
    from accounts.models import CustomUser

    advisor = application.advisor
    if application.role != CustomUser.Role.STUDENT or advisor is None:
        return
    if not advisor.email:
        return

    context = {
        "advisor": advisor,
        "application": application,
        "review_url": _absolute_url(reverse("advisee_applications")),
        "reminder": reminder,
        "site_url": settings.SITE_URL.rstrip("/"),
    }
    subject = (
        f"{'Reminder: ' if reminder else ''}[Action Required] A student listed you as their advisor: "
        f"{application.first_name} {application.last_name}"
    )
    text_body = render_to_string("emails/advisor_review.txt", context)
    html_body = render_to_string("emails/advisor_review.html", context)

    message = EmailMultiAlternatives(
        subject,
        text_body,
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=[advisor.email],
        reply_to=[application.email],
        headers=cm_headers(),
    )
    message.attach_alternative(html_body, "text/html")
    attach_logo(message)
    message.send(fail_silently=fail_silently)


def send_student_awaiting_advisor_email(application, fail_silently=True):
    """Tell a student their application is still waiting on their advisor.

    Sent once, a week after applying (accounts.management.commands.remind_advisors).
    No-op without an advisor, since there is then nobody for them to wait on.
    """
    advisor = application.advisor
    if advisor is None or not application.email:
        return
    context = {
        "application": application,
        "advisor": advisor,
        "site_url": settings.SITE_URL.rstrip("/"),
    }
    subject = "Your Labor Hub application is waiting for your advisor"
    text_body = render_to_string("emails/student_awaiting_advisor.txt", context)
    html_body = render_to_string("emails/student_awaiting_advisor.html", context)

    message = EmailMultiAlternatives(
        subject,
        text_body,
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=[application.email],
        reply_to=default_reply_to(),
        headers=cm_headers(),
    )
    message.attach_alternative(html_body, "text/html")
    attach_logo(message)
    message.send(fail_silently=fail_silently)


def send_student_deactivation_warning(user, deactivation_date, fail_silently=True):
    """Tell a student their account closes on ``deactivation_date``.

    Same shape as the other transactional emails here; failures are swallowed
    so one bad address can't stop the daily run for everyone else.
    """
    context = {
        "user": user,
        "deactivation_date": deactivation_date,
        "apply_url": _absolute_url(reverse("apply_researcher")),
        "site_url": settings.SITE_URL.rstrip("/"),
    }
    subject = "Your Labor Hub student account will be deactivated"
    text_body = render_to_string("emails/student_deactivation.txt", context)
    html_body = render_to_string("emails/student_deactivation.html", context)

    message = EmailMultiAlternatives(
        subject,
        text_body,
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=[user.email],
        reply_to=default_reply_to(),
        headers=cm_headers(),
    )
    message.attach_alternative(html_body, "text/html")
    attach_logo(message)
    return message.send(fail_silently=fail_silently)


def send_newsletter_confirmation_email(email, name, confirm_url=None, fail_silently=True):
    """The double opt-in email for a non-member newsletter sign-up. Without
    ``confirm_url`` the address already belongs to a member, who is pointed to
    their settings instead (nothing is created, and the page never says which)."""
    context = {
        "name": name, "confirm_url": confirm_url,
        "settings_url": _absolute_url(reverse("settings")),
        "site_url": settings.SITE_URL.rstrip("/"),
    }
    message = EmailMultiAlternatives(
        "Confirm your Labor Hub newsletter subscription" if confirm_url
        else "Your Labor Hub newsletter settings",
        render_to_string("emails/newsletter_confirm.txt", context),
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=[email],
        reply_to=default_reply_to(),
        headers=cm_headers(),
    )
    message.attach_alternative(render_to_string("emails/newsletter_confirm.html", context), "text/html")
    attach_logo(message)
    message.send(fail_silently=fail_silently)
