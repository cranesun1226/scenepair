from django.contrib import admin
from django.http import JsonResponse
from django.urls import include, path


def health(request):
    return JsonResponse({"status": "ok"})


urlpatterns = [
    path("api/", include("accounts.urls")),
    path("api/business/", include("matching.business_urls")),
    path("api/matching/", include("matching.urls")),
    path("api/", include("creators.views")),
    path("admin/", admin.site.urls),
    path("api/health/", health, name="health"),
]
