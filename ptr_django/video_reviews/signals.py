from django.db import transaction
from django.db.models.signals import post_delete
from django.dispatch import receiver

from .models import VideoReview
from .storage import remove_files


@receiver(post_delete, sender=VideoReview)
def delete_private_files(sender, instance, **kwargs):
    transaction.on_commit(lambda review_id=instance.pk: remove_files(review_id))
