from django.urls import path

from video_reviews.urls import routes as video_review_routes

from . import advertisers, chat_sessions, home, inquiries, logos, views
from .chat_archive import archive_view
from .chat_records import records_view
from .discovery_summary import summary_view
from .workspace_api import offer_detail_view, workspace_view

urlpatterns = video_review_routes("creator") + [
    path("chat-sessions/resolve/", chat_sessions.resolve_view("creator")),
    path("chat-sessions/<uuid:session_id>/room/", chat_sessions.room_view("creator")),
    path(
        "chat-sessions/<uuid:session_id>/room/messages/",
        chat_sessions.mutation_view("creator", "messages"),
    ),
    path(
        "chat-sessions/<uuid:session_id>/room/read/", chat_sessions.mutation_view("creator", "read")
    ),
    path(
        "chat-sessions/<uuid:session_id>/room/files/",
        chat_sessions.mutation_view("creator", "files"),
    ),
    path(
        "chat-sessions/<uuid:session_id>/room/files/<uuid:file_id>/",
        chat_sessions.file_view("creator"),
    ),
    path("summary/", summary_view),
    path("chat-archive/", archive_view("creator")),
    path("chat-records/", records_view("creator")),
    path("workspace/", workspace_view("creator")),
    path("offers/<uuid:offer_id>/", offer_detail_view("creator")),
    path("home/", home.home_view),
    path("home/topics/", home.home_topics_view),
    path("home/rankings/", home.home_rankings_view),
    path("videos/", home.video_search_view),
    path("advertisers/", advertisers.list_view),
    path("advertisers/<uuid:advertiser_id>/", advertisers.detail_view),
    path("advertisers/<uuid:advertiser_id>/pitch/", advertisers.pitch_view),
    path("advertisers/<uuid:advertiser_id>/logo/", advertisers.logo_view("creator")),
    path("inquiries/", inquiries.list_view("creator")),
    path("inquiries/resolve/", inquiries.resolve_view("creator")),
    path("inquiries/start/", inquiries.start_view("creator")),
    path("inquiries/<uuid:inquiry_id>/room/", inquiries.room_view("creator")),
    path("inquiries/<uuid:inquiry_id>/convert/", inquiries.convert_view("creator")),
    path("inquiries/<uuid:inquiry_id>/room/files/<uuid:file_id>/", inquiries.file_view("creator")),
    path(
        "inquiries/<uuid:inquiry_id>/room/messages/", inquiries.mutation_view("creator", "messages")
    ),
    path("inquiries/<uuid:inquiry_id>/room/read/", inquiries.mutation_view("creator", "read")),
    path("inquiries/<uuid:inquiry_id>/room/files/", inquiries.mutation_view("creator", "files")),
    path("inquiries/<uuid:inquiry_id>/room/close/", inquiries.mutation_view("creator", "close")),
    path("logos/<uuid:logo_id>/", logos.image_view("creator")),
    path("channels/<uuid:channel_id>/profile/", views.collaboration),
    path("channels/<uuid:channel_id>/profile/save/", views.save_collaboration),
    path("channels/<uuid:channel_id>/profile/clear/", views.removed_feature_view("creator")),
    path("channels/<uuid:channel_id>/profile/visibility/", views.removed_feature_view("creator")),
    path(
        "channels/<uuid:channel_id>/profile/analytics-consent/revoke/",
        views.revoke_discovery_analytics,
    ),
    path("channels/<uuid:channel_id>/profile/preview/", views.collaboration_preview),
    path(
        "channels/<uuid:channel_id>/profile/clear-impact/",
        views.removed_feature_view("creator", ("GET",)),
    ),
    path("discover/", advertisers.list_view),
    path("companies/", advertisers.list_view),
    path("company-directory/", advertisers.list_view),
    path("company-directory/<uuid:entry_id>/logo/", advertisers.legacy_logo_view),
    path("companies/<int:business_id>/campaigns/", views.removed_feature_view("creator", ("GET",))),
    path("campaigns/<uuid:campaign_id>/", views.removed_feature_view("creator", ("GET",))),
    path("campaigns/<uuid:campaign_id>/apply/", views.removed_feature_view("creator", ("POST",))),
    path("companies/<int:business_id>/", advertisers.legacy_company_view),
    path("companies/<int:business_id>/pitch/", views.removed_feature_view("creator", ("POST",))),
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
    path("blocks/", views.removed_feature_view("creator", ("GET", "POST"))),
    path("blocks/<int:block_id>/delete/", views.removed_feature_view("creator")),
    path("notifications/", views.notifications_view("creator")),
    path("notifications/<int:notification_id>/read/", views.read_notification_view("creator")),
]
