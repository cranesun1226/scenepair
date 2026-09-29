from django.urls import path

from . import views

urlpatterns = [
    path("wallet/", views.wallet_view),
    path("orders/", views.order_view),
    path("orders/<uuid:order_id>/", views.order_status_view),
    path("orders/<uuid:order_id>/confirm/", views.confirm_view),
    path("orders/<uuid:order_id>/recover/", views.order_recover_view),
    path("orders/<uuid:order_id>/refunds/", views.refund_view),
    path("unlock-quotes/", views.quote_view),
    path("unlock-quotes/<uuid:quote_id>/confirm/", views.unlock_view),
]
