from django.urls import path

from . import views

urlpatterns = [
    path("auth/kakao/start/", views.start),
    path("auth/kakao/callback/", views.callback),
    path("auth/kakao/unlink/", views.unlink),
    path("account/contact/", views.contact),
    path("account/contact/save/", views.save_contact),
    path("account/contact/email/", views.request_email),
    path("account/contact/email/confirm/", views.confirm_email),
    path("webhooks/kakao/unlink/", views.unlink),
]
