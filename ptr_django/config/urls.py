from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/", include("accounts.urls")),
    path("api/", include("growth.urls")),
    path("api/", include("meta_ads.urls")),
    path("api/", include("creative_agent.urls")),
    path("api/", include("seed_preparation.urls")),
    path("api/", include("seed_enrollment.urls")),
]
