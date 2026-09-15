from django.contrib import admin
from django.http import JsonResponse
from django.urls import include, path


def health(request):
    return JsonResponse({"status": "ok"})


urlpatterns = [
    path("api/", include("creators.views")),
    path("admin/", admin.site.urls),
    path("api/health/", health, name="health"),
]
