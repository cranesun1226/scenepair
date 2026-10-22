from django.urls import path

from . import beta, entry, views

urlpatterns = [
    path("beta/interest/", beta.interest),
    path("entry/me/", entry.me),
    path("entry/email/start/", entry.email_start),
    path("entry/email/password/", entry.create_password),
    path("entry/role/", entry.select_role),
    path("entry/email/", entry.email_continue),
    path("entry/email/verify/", entry.email_verify),
    path("entry/email/resend/", entry.email_resend),
    path("entry/password-reset/", entry.password_reset),
    path("entry/password-reset/confirm/", entry.reset_confirm),
    path("entry/phone/send/", entry.phone_send),
    path("entry/phone/verify/", entry.phone_verify),
    path("entry/complete/", entry.complete),
    path("entry/restart/", entry.restart),
    path("entry/kakao/start/", entry.kakao_start),
    path("entry/kakao/callback/", entry.kakao_callback),
    path("entry/bridge/", entry.bridge_issue),
    path("auth/entry/start/", entry.bridge_start),
    path("auth/entry/finish/", entry.bridge_finish),
    path("auth/kakao/start/", views.start),
    path("auth/kakao/callback/", views.callback),
    path("auth/kakao/unlink/", views.unlink),
    path("account/email-notifications/", views.email_notifications),
    path("account/logout-everywhere/", views.removed_feature),
    path("account/withdraw/", views.withdraw),
    path("webhooks/kakao/unlink/", views.unlink),
]
