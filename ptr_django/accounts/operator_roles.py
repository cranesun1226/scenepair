from django.contrib.auth.models import Group, Permission
from django.db import OperationalError, ProgrammingError
from django.db.models import Q

OPERATIONS_MANAGER = "포투런 운영 관리자"
OPERATIONS_VIEWER = "포투런 운영 조회자"
SERVICE_APPS = {"accounts", "creators", "matching", "advertiser_research", "billing", "compliance"}


def sync_operator_roles(sender=None, using="default", **kwargs):
    """표준 운영 그룹을 멱등하게 맞춘다. 사용자는 명시적으로 그룹에 배정한다."""

    try:
        viewer_permissions = Permission.objects.using(using).filter(
            Q(
                content_type__app_label__in=SERVICE_APPS,
                codename__startswith="view_",
            )
            | Q(
                content_type__app_label="auth",
                content_type__model="user",
                codename="view_user",
            )
        )
        manager_permissions = Permission.objects.using(using).filter(
            Q(
                content_type__app_label__in=SERVICE_APPS,
                codename__regex=r"^(add|change|view)_",
            )
            | Q(
                content_type__app_label="auth",
                content_type__model="user",
                codename__in=["view_user", "change_user"],
            )
        )

        viewer_permissions = viewer_permissions.exclude(
            content_type__app_label="matching",
            content_type__model__in=["block", "campaign", "campaignmessage", "campaignreadcursor"],
        )
        manager_permissions = manager_permissions.exclude(
            content_type__app_label="matching",
            content_type__model__in=["block", "campaign", "campaignmessage", "campaignreadcursor"],
        )

        viewer, _ = Group.objects.using(using).get_or_create(name=OPERATIONS_VIEWER)
        manager, _ = Group.objects.using(using).get_or_create(name=OPERATIONS_MANAGER)
        viewer_permissions = viewer_permissions.exclude(
            content_type__model__in=["admincredential", "adminauthlimit", "adminauditevent"]
        )
        manager_permissions = manager_permissions.exclude(
            content_type__model__in=["admincredential", "adminauthlimit", "adminauditevent"]
        )
        viewer.permissions.set(viewer_permissions)
        manager.permissions.set(manager_permissions)
    except (OperationalError, ProgrammingError):
        # migrate 도중 아직 auth/contenttypes 테이블이 준비되지 않은 호출은 다음
        # post_migrate 신호에서 다시 실행된다.
        return
