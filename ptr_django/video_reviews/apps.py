from django.apps import AppConfig


class VideoReviewsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "video_reviews"

    def ready(self):
        from . import signals  # noqa: F401
