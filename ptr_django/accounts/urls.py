from django.urls import path

from . import views

urlpatterns = [
    path("auth/csrf/", views.csrf),
    path("auth/kakao/start/", views.kakao_start),
    path("auth/kakao/callback/", views.kakao_callback),
    path("auth/me/", views.me),
    path("auth/logout/", views.logout_view),
    path("auth/logout-all/", views.logout_all),
    path("account/consent-documents/", views.consent_documents),
    path("account/signup/complete/", views.signup_complete),
    path("account/consents/", views.accept_consents),
    path("account/profile/", views.profile),
]
