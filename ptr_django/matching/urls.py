from django.urls import path

from . import views

urlpatterns = [
    path("channels/<uuid:channel_id>/profile/", views.collaboration),
    path("channels/<uuid:channel_id>/profile/save/", views.save_collaboration),
    path("offers/", views.offers_view("creator")),
    path("offers/<uuid:offer_id>/action/", views.offer_action_view("creator")),
    path("offers/<uuid:offer_id>/discussion/", views.discussion_view("creator")),
    path("notifications/", views.notifications_view("creator")),
    path("notifications/<int:notification_id>/read/", views.read_notification_view("creator")),
]
