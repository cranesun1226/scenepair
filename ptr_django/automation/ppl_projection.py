"""Classify changed relations on writes, migrations, or an explicit rebuild."""

from django.db import transaction

from .ppl_categories import CLASSIFICATION_VERSION, classify_relation


def refresh_categories(
    *, evidence_ids=None, brand_id=None, using="default", batch_size=250, apps=None
):
    if apps is None:
        from .models import AutomaticEvidence, AutomaticEvidenceCategory
    else:
        AutomaticEvidence = apps.get_model("advertiser_research", "AutomaticEvidence")
        AutomaticEvidenceCategory = apps.get_model(
            "advertiser_research", "AutomaticEvidenceCategory"
        )

    candidates = AutomaticEvidence.objects.using(using).exclude(
        category_version=CLASSIFICATION_VERSION
    )
    if evidence_ids is not None:
        candidates = candidates.filter(pk__in=evidence_ids)
    if brand_id is not None:
        candidates = candidates.filter(brand_id=brand_id)
    last_pk, refreshed = 0, 0
    while True:
        with transaction.atomic(using=using):
            rows = list(
                candidates.filter(pk__gt=last_pk)
                .order_by("pk")
                .select_for_update(of=("self",))
                .select_related("brand")
                .only("product", "keywords", "excerpt", "promoted_names", "brand__brand")[
                    :batch_size
                ]
            )
            if not rows:
                break
            ids = [row.pk for row in rows]
            categories = [
                AutomaticEvidenceCategory(evidence_id=row.pk, category=category)
                for row in rows
                for category in classify_relation(
                    product=row.product or "",
                    keywords=row.keywords or [],
                    excerpt=row.excerpt or "",
                    brand=row.brand.brand or "",
                    promoted_names=row.promoted_names or [],
                )
            ]
            AutomaticEvidenceCategory.objects.using(using).filter(evidence_id__in=ids).delete()
            AutomaticEvidenceCategory.objects.using(using).bulk_create(categories, batch_size=1000)
            # Unknown (empty categories) is also a completed classification.
            AutomaticEvidence.objects.using(using).filter(pk__in=ids).update(
                category_version=CLASSIFICATION_VERSION
            )
            last_pk = ids[-1]
            refreshed += len(rows)
        if len(rows) < batch_size:
            break
    return refreshed
