from django.urls import path

from . import views

urlpatterns = [
    path("auth/kakao/start/", views.start),
    path("auth/kakao/callback/", views.callback),
    path("auth/kakao/unlink/", views.unlink),
    path("account/email-notifications/", views.email_notifications),
    path("account/talk-notifications/", views.talk_notifications),
    path("webhooks/kakao/unlink/", views.unlink),
]
