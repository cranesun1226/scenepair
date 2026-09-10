from django.db import transaction
from django.utils import timezone

from meta_ads.models import MetaPageAsset

from .client import MetaClient
from .connections import connection_token

PUBLISH_SCOPE = "ads_management"
PAGE_AD_TASKS = {"ADVERTISE", "MANAGE"}


def missing_publish_permissions(connection, pages=None):
    missing = []
    if PUBLISH_SCOPE not in connection.granted_scopes:
        missing.append(PUBLISH_SCOPE)
    pages = pages if pages is not None else connection.page_assets.filter(inaccessible_at__isnull=True)
    if not any(PAGE_AD_TASKS.intersection(page.tasks) for page in pages):
        missing.append("page_advertising_task")
    return missing


def refresh_page_assets(connection):
    client = MetaClient(connection_token(connection))
    cursor = ""
    results = []
    while True:
        page, cursor = client.list_pages(cursor)
        results.extend(page)
        if not cursor:
            break
    now = timezone.now()
    seen = set()
    with transaction.atomic():
        for item in results:
            seen.add(item.external_id)
            MetaPageAsset.objects.update_or_create(
                connection=connection,
                external_id=item.external_id,
                defaults={
                    "name": item.name,
                    "tasks": item.tasks,
                    "last_validated_at": now,
                    "inaccessible_at": None,
                },
            )
        connection.page_assets.exclude(external_id__in=seen).update(inaccessible_at=now)
    return list(connection.page_assets.filter(external_id__in=seen, inaccessible_at__isnull=True))
