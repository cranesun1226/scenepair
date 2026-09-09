from django.urls import path

from . import views

urlpatterns = [
    path("health/", views.health),
    path("options/", views.options),
    path("submissions/", views.submit),
    path("submissions/<uuid:token>/", views.receipt),
    path("visits/", views.visit),
    path("matches/", views.match),
    path("go/<uuid:token>/", views.go),
]
