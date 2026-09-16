from django.urls import path

from . import views

urlpatterns = [
    path("channels/<uuid:channel_id>/profile/", views.collaboration),
    path("channels/<uuid:channel_id>/profile/save/", views.save_collaboration),
    path("offers/", views.offers_view("creator")),
    path("offers/<uuid:offer_id>/action/", views.offer_action_view("creator")),
    path("offers/<uuid:offer_id>/room/", views.room_view("creator")),
    path("offers/<uuid:offer_id>/room/messages/", views.room_messages_view("creator")),
    path("offers/<uuid:offer_id>/room/read/", views.room_read_view("creator")),
    path("offers/<uuid:offer_id>/room/progress/", views.room_progress_view("creator")),
    path("offers/<uuid:offer_id>/room/events/", views.room_events_view("creator")),
    path("notifications/", views.notifications_view("creator")),
    path("notifications/<int:notification_id>/read/", views.read_notification_view("creator")),
]
