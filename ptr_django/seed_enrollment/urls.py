from django.urls import path

from . import views

urlpatterns = [
    path("billing/config/", views.billing_config),
    path("billing/balance/", views.balance),
    path("billing/transactions/", views.transactions),
    path("billing/webhooks/toss/", views.toss_webhook),
    path("seed-enrollment-quotes/", views.quotes),
    path("seed-enrollments/", views.enrollments),
    path("seed-orders/", views.orders),
    path("seed-orders/<uuid:order_id>/", views.order_detail),
    path("seed-orders/<uuid:order_id>/confirm/", views.order_confirm),
    path("seed-orders/<uuid:order_id>/refresh-payment/", views.order_refresh),
    path("seed-orders/<uuid:order_id>/cancel/", views.order_cancel),
    path("seed-orders/<uuid:order_id>/assets/<int:slot>/", views.order_asset),
]
