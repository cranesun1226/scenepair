from django.urls import path

from . import views

urlpatterns = [
    path("channels/<uuid:channel_id>/profile/", views.collaboration),
    path("channels/<uuid:channel_id>/profile/save/", views.save_collaboration),
    path("channels/<uuid:channel_id>/profile/clear/", views.clear_collaboration),
    path("channels/<uuid:channel_id>/profile/visibility/", views.set_collaboration_visibility),
    path("channels/<uuid:channel_id>/profile/preview/", views.collaboration_preview),
    path("channels/<uuid:channel_id>/profile/clear-impact/", views.collaboration_clear_impact),
    path("discover/", views.discover_feed),
    path("companies/", views.company_list),
    path("companies/<int:business_id>/campaigns/", views.company_campaign_list),
    path("campaigns/<uuid:campaign_id>/", views.market_campaign_detail),
    path("campaigns/<uuid:campaign_id>/apply/", views.apply_campaign),
    path("companies/<int:business_id>/", views.company_directory_detail),
    path("companies/<int:business_id>/pitch/", views.pitch_company),
    path("offers/", views.offers_view("creator")),
    path("chat-pins/", views.chat_pins_view("creator")),
    path("offers/<uuid:offer_id>/action/", views.offer_action_view("creator")),
    path("offers/<uuid:offer_id>/schedule/ack/", views.schedule_ack_view("creator")),
    path("offers/<uuid:offer_id>/schedule/propose/", views.schedule_propose_view("creator")),
    path("offers/<uuid:offer_id>/room/", views.room_view("creator")),
    path("offers/<uuid:offer_id>/room/messages/", views.room_messages_view("creator")),
    path("offers/<uuid:offer_id>/room/read/", views.room_read_view("creator")),
    path("offers/<uuid:offer_id>/room/progress/", views.room_progress_view("creator")),
    path("offers/<uuid:offer_id>/room/events/", views.room_events_view("creator")),
    path("offers/<uuid:offer_id>/room/files/", views.room_file_upload_view("creator")),
    path(
        "offers/<uuid:offer_id>/room/files/<uuid:file_id>/",
        views.room_file_download_view("creator"),
    ),
    path("phrases/", views.quick_phrases_view("creator")),
    path(
        "phrases/<int:phrase_id>/delete/",
        views.quick_phrase_delete_view("creator"),
    ),
    path("reports/", views.reports_view("creator")),
    path("blocks/", views.blocks_view("creator")),
    path("blocks/<int:block_id>/delete/", views.block_delete_view("creator")),
    path("notifications/", views.notifications_view("creator")),
    path("notifications/<int:notification_id>/read/", views.read_notification_view("creator")),
]
