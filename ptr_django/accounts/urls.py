from django.urls import path

from . import views

urlpatterns = [
    path("auth/kakao/start/", views.start),
    path("auth/kakao/callback/", views.callback),
    path("auth/kakao/unlink/", views.unlink),
    path("account/email-notifications/", views.email_notifications),
    path("account/logout-everywhere/", views.logout_everywhere),
    path("account/withdraw/", views.withdraw),
    path("webhooks/kakao/unlink/", views.unlink),
]
