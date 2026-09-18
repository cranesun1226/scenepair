from django.urls import path

from accounts import views as accounts

from . import views

urlpatterns = [
    path("auth/me/", views.business_me),
    path("auth/kakao/start/", accounts.start),
    path("auth/kakao/callback/", accounts.callback),
    path("auth/logout/", views.business_logout),
    path("profile/", views.save_business),
    path("verification/email/", views.verify_email),
    path("verification/email/confirm/", views.confirm_email),
    path("verification/documents/", views.submit_document),
    path("verification/documents/<uuid:document_id>/delete/", views.delete_document),
    path("campaigns/", views.campaigns),
    path("campaigns/save/", views.save_campaign),
    path("campaigns/<uuid:campaign_id>/save/", views.save_campaign),
    path("campaigns/<uuid:campaign_id>/close/", views.close_campaign),
    path("campaigns/<uuid:campaign_id>/publish/", views.publish_campaign),
    path("campaigns/<uuid:campaign_id>/consultation/", views.campaign_consultation),
    path("campaigns/<uuid:campaign_id>/consultation/messages/", views.campaign_consultation_message),
    path("campaigns/<uuid:campaign_id>/consultation/read/", views.campaign_consultation_read),
    path("creators/", views.creator_directory),
    path("creators/<uuid:channel_id>/", views.creator_directory_detail),
    path("offers/propose/", views.propose_creator),
    path("offers/", views.offers_view("business")),
    path("offers/<uuid:offer_id>/action/", views.offer_action_view("business")),
    path("offers/<uuid:offer_id>/schedule/ack/", views.schedule_ack_view("business")),
    path("offers/<uuid:offer_id>/schedule/propose/", views.schedule_propose_view("business")),
    path("offers/<uuid:offer_id>/room/", views.room_view("business")),
    path("offers/<uuid:offer_id>/room/messages/", views.room_messages_view("business")),
    path("offers/<uuid:offer_id>/room/read/", views.room_read_view("business")),
    path("offers/<uuid:offer_id>/room/progress/", views.room_progress_view("business")),
    path("offers/<uuid:offer_id>/room/events/", views.room_events_view("business")),
    path("offers/<uuid:offer_id>/room/files/", views.room_file_upload_view("business")),
    path(
        "offers/<uuid:offer_id>/room/files/<uuid:file_id>/",
        views.room_file_download_view("business"),
    ),
    path("phrases/", views.quick_phrases_view("business")),
    path(
        "phrases/<int:phrase_id>/delete/",
        views.quick_phrase_delete_view("business"),
    ),
    path("reports/", views.reports_view("business")),
    path("blocks/", views.blocks_view("business")),
    path("blocks/<int:block_id>/delete/", views.block_delete_view("business")),
    path("notifications/", views.notifications_view("business")),
    path("notifications/<int:notification_id>/read/", views.read_notification_view("business")),
]
