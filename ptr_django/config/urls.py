from django.contrib import admin
from django.http import JsonResponse
from django.urls import include, path

from accounts.qa_views import local_qa_login
from advertiser_research.collection import internal_view
from billing.views import webhook as toss_webhook
from config.admin_route import ADMIN_PATH


def health(request):
    return JsonResponse({"status": "ok"})



urlpatterns = [
    path("api/", include("compliance.views")),
    path("internal/advertiser-research/v1/<str:operation>/", internal_view),
    path("api/business/credits/", include("billing.urls")),
    path("api/payments/toss/webhook/", toss_webhook),
    path("api/qa/login/", local_qa_login, name="local_qa_login"),
    path("api/", include("accounts.urls")),
    path("api/business/", include("matching.business_urls")),
    path("api/matching/", include("matching.urls")),
    path("api/", include("creators.views")),
    path(ADMIN_PATH, admin.site.urls),
    path("api/health/", health, name="health"),
]
