from django.contrib.admin.apps import AdminConfig


class OperationsAdminConfig(AdminConfig):
    """포투런 운영 업무에 맞춘 AdminSite를 기본 사이트로 사용한다."""

    default_site = "config.admin.OperationsAdminSite"

