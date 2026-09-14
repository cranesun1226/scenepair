from django.urls import path

from . import views

urlpatterns = [
    path("advertiser/work-items/", views.work_items),
    path("advertiser/work-items/resolve/", views.resolve_work_item),
    path("advertiser/seed-preparations/", views.preparations),
    path("advertiser/seed-preparations/<uuid:preparation_id>/", views.preparation_detail),
    path("advertiser/seed-preparations/<uuid:preparation_id>/analyze/", views.analyze),
    path("advertiser/seed-preparations/<uuid:preparation_id>/start/", views.start),
    path("advertiser/seed-preparations/<uuid:preparation_id>/resume/", views.resume),
    path("advertiser/seed-preparations/<uuid:preparation_id>/revalidate-import/", views.revalidate_import_view),
    path("advertiser/seed-preparations/<uuid:preparation_id>/request-review/", views.request_review),
    path("advertiser/seed-preparations/<uuid:preparation_id>/cancel-run/", views.cancel_run_view),
    path("advertiser/seed-preparations/<uuid:preparation_id>/cancel-review/", views.cancel_review_view),
    path("advertiser/seed-preparations/<uuid:preparation_id>/generate/", views.generate),
    path("advertiser/seed-preparations/<uuid:preparation_id>/drafts/<uuid:draft_id>/", views.edit_draft_view),
    path("advertiser/seed-preparations/<uuid:preparation_id>/drafts/<uuid:draft_id>/regenerate/", views.regenerate_draft_view),
    path("advertiser/seed-preparations/<uuid:preparation_id>/approve/", views.approve),
    path("advertiser/seed-preparations/<uuid:preparation_id>/revoke-approval/", views.revoke),
    path("advertiser/seed-preparations/<uuid:preparation_id>/edit-product/", views.edit_product_view),
    path("advertiser/seed-preparations/<uuid:preparation_id>/archive/", views.archive),
    path("advertiser/seed-preparations/<uuid:preparation_id>/trash/", views.trash),
    path("advertiser/seed-preparations/<uuid:preparation_id>/restore/", views.restore),
    path("advertiser/seed-preparations/<uuid:preparation_id>/history/", views.history),
]
