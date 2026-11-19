from django.urls import path

from .views import collection_view, export_view, file_view, review_view


def routes(side):
    return [
        path("video-reviews/", collection_view(side)),
        path("video-reviews/<uuid:review_id>/", review_view(side)),
        path("video-reviews/<uuid:review_id>/files/<str:asset>/", file_view(side)),
        path("video-reviews/<uuid:review_id>/exports/<str:kind>/", export_view(side)),
    ]
