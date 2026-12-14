from django.db.models.signals import post_delete, post_save
from django.db import transaction
from django.dispatch import receiver
from .models import Profile, CustomUser, Subscriber


@receiver(post_save, sender=CustomUser)
def create_profile(sender, instance, created, **kwargs):
    if created:
        Profile.objects.create(
            user=instance,
            position='',
            department='',
            country_code='',
            website='',
            biography='',
            research_interests=[]
        )

@receiver(post_save, sender=CustomUser)
def save_profile(sender, instance, **kwargs):
    # Only save if profile exists
    if hasattr(instance, 'profile'):
        instance.profile.save()


@receiver(post_save, sender=Profile)
def sync_to_campaign_monitor(sender, instance, **kwargs):
    """Queue a CM list update when preferences or account state changed."""
    from .cm_sync import queue_sync
    queue_sync(instance)


@receiver(post_save, sender=Subscriber)
def sync_subscriber_to_campaign_monitor(sender, instance, **kwargs):
    from .cm_sync import queue_subscriber_sync
    queue_subscriber_sync(instance)


@receiver(post_delete, sender=Subscriber)
def remove_subscriber_from_campaign_monitor(sender, instance, **kwargs):
    from .cm_sync import remove_subscriber
    transaction.on_commit(lambda: remove_subscriber(instance.email))
