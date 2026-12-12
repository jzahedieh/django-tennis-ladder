import datetime
from django.db.models.signals import post_save, pre_save
from django.dispatch import receiver

from ladder.models import LadderSubscription, League, Season
from ladder.services.notifications import notify_ladder_season_published


@receiver(post_save, sender=League)
def auto_subscribe_on_league_create(sender, instance: League, created, **kwargs):
    if not created:
        return
    player = instance.player
    # only if the player has a linked user
    if getattr(player, "user_id", None):
        LadderSubscription.objects.get_or_create(
            ladder=instance.ladder,
            user=player.user,
            defaults={'subscribed_at': datetime.date.today()}
        )


@receiver(pre_save, sender=Season)
def track_season_draft_state(sender, instance: Season, **kwargs):
    if instance.pk is not None:
        instance._was_draft = bool(
            Season.objects.filter(pk=instance.pk)
            .values_list("is_draft", flat=True)
            .first()
        )
    else:
        instance._was_draft = False


@receiver(post_save, sender=Season)
def notify_on_season_publish(sender, instance: Season, created, **kwargs):
    if not created and getattr(instance, "_was_draft", False) and not instance.is_draft:
        notify_ladder_season_published(instance)
