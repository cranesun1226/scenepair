from django.urls import path

from . import views

urlpatterns = [
    path("advertiser/integrations/meta/", views.integration_status),
    path("advertiser/integrations/meta/connect/", views.connect),
    path("integrations/meta/callback/", views.callback),
    path("advertiser/integrations/meta/ad-accounts/", views.ad_accounts),
    path("advertiser/integrations/meta/ad-account/", views.choose_ad_account),
    path("advertiser/integrations/meta/publish-assets/", views.publish_assets),
    path("advertiser/integrations/meta/campaigns/", views.campaigns),
    path("advertiser/integrations/meta/disconnect/", views.disconnect_view),
    path("advertiser/integrations/meta/sync/", views.sync),
    path("advertiser/integrations/meta/jobs/<uuid:job_id>/", views.job_detail),
    path("advertiser/products/<uuid:product_id>/experiments/", views.product_experiments),
    path("advertiser/experiments/<int:experiment_id>/meta-binding/", views.binding_view),
    path("advertiser/experiments/<int:experiment_id>/report/", views.report),
    path("integrations/meta/deauthorize/", views.deauthorize),
    path("integrations/meta/data-deletion/", views.data_deletion),
    path("integrations/meta/data-deletion/<str:code>/", views.data_deletion_status),
]
