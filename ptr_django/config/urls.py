from django.contrib import admin
from django.http import JsonResponse
from django.urls import include, path

from accounts.qa_views import local_qa_login
from config.admin_route import ADMIN_PATH


def health(request):
    return JsonResponse({"status": "ok"})


urlpatterns = [
    path("api/qa/login/", local_qa_login, name="local_qa_login"),
    path("api/", include("accounts.urls")),
    path("api/business/", include("matching.business_urls")),
    path("api/matching/", include("matching.urls")),
    path("api/", include("creators.views")),
    path(ADMIN_PATH, admin.site.urls),
    path("api/health/", health, name="health"),
]
