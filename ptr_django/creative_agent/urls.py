from django.urls import path

from . import views

urlpatterns = [
    path("advertiser/creative-projects/", views.projects),
    path("advertiser/creative-projects/<uuid:project_id>/", views.project_detail),
    path("advertiser/creative-projects/<uuid:project_id>/runs/", views.project_runs),
    path("advertiser/creative-projects/<uuid:project_id>/runs/<uuid:run_id>/", views.run_detail),
    path(
        "advertiser/creative-projects/<uuid:project_id>/runs/<uuid:run_id>/cancel/",
        views.cancel_run,
    ),
    path("advertiser/creative-projects/<uuid:project_id>/sources/", views.sources),
    path("advertiser/creative-projects/<uuid:project_id>/assets/", views.upload_asset),
    path(
        "advertiser/creative-projects/<uuid:project_id>/assets/<uuid:asset_id>/",
        views.delete_asset,
    ),
    path(
        "advertiser/creative-projects/<uuid:project_id>/assets/<uuid:asset_id>/content/",
        views.asset_content,
    ),
    path("advertiser/creative-projects/<uuid:project_id>/archive/", views.archive),
    path("advertiser/creative-drafts/<uuid:draft_id>/", views.edit_draft),
    path("advertiser/creative-drafts/<uuid:draft_id>/regenerate/", views.regenerate_draft),
    path("advertiser/creative-drafts/<uuid:draft_id>/approve/", views.approve_draft),
    path("advertiser/creative-approvals/<uuid:approval_id>/revoke/", views.revoke_approval),
    path(
        "advertiser/creative-approvals/<uuid:approval_id>/registrations/",
        views.create_registration,
    ),
    path("advertiser/creative-registrations/<uuid:registration_id>/", views.registration_detail),
    path(
        "advertiser/creative-registrations/<uuid:registration_id>/export/",
        views.export_registration,
    ),
    path(
        "advertiser/creative-registrations/<uuid:registration_id>/publish/",
        views.publish_registration,
    ),
    path(
        "advertiser/creative-registrations/<uuid:registration_id>/retry/",
        views.retry_registration,
    ),
    path(
        "advertiser/creative-registrations/<uuid:registration_id>/cancel/",
        views.cancel_registration,
    ),
]
