"""Load a bounded public PPL allowlist for the local signed-in preview.

Run through manage.py shell with PPL_CATEGORY_PREVIEW=1. This does not restore
users, provider tokens, jobs or full descriptions from production.
"""

import gzip
import json
import os
from datetime import datetime
from pathlib import Path

from automation.models import (
    AutomaticBrand,
    AutomaticEvidence,
    CollectionJob,
    VideoSnapshot,
)
from automation.ppl_categories import CATEGORIES, classify_relation
from automation.youtube_advertiser_contract import VERSION, observed_identity
from creators.models import Channel
from django.conf import settings
from django.db import transaction
from django.utils import timezone
from matching.directory_services import validate_publication
from matching.models import (
    AdvertisingCandidate,
    CompanyAdvertisingEvidence,
    CompanyDirectoryEntry,
)

MARKER = "local-ppl-category-preview-v1"
CORPUS = Path("automation/collector/research-data/ppl-20261011")


def fields(ad, excerpt=None):
    return classify_relation(
        product=ad["product"],
        keywords=ad["keywords"],
        excerpt=excerpt if excerpt is not None else ad["excerpt"],
        brand=ad["brand"],
        promoted_names=ad["promoted_names"],
    )


def minimal_quote(ad):
    anchors = [value.casefold() for value in [ad["product"], ad["brand"]] if value]
    lines = ad["excerpt"].splitlines()
    selected = []
    for index, line in enumerate(lines):
        if not any(value in line.casefold() for value in anchors):
            continue
        for candidate in lines[max(0, index - 1) : index + 2]:
            if any(
                word in candidate
                for word in [
                    "계좌",
                    "후원",
                    "[email]",
                    "[phone]",
                    "[address]",
                    "카카오톡",
                    "비밀번호",
                    "비번",
                ]
            ):
                continue
            if len(candidate) <= 600 and candidate not in selected:
                selected.append(candidate)
    return "\n".join(selected[:12])


def main():
    if (
        os.environ.get("PPL_CATEGORY_PREVIEW") != "1"
        or not settings.DEBUG
        or settings.TOSS_MODE == "live"
        or not settings.PUBLIC_SITE_URL.startswith("http://localhost")
    ):
        raise RuntimeError("Explicit offline localhost development preview only")
    from django.contrib.auth import get_user_model

    baseline = (
        get_user_model().objects.count(),
        Channel.objects.count(),
        CollectionJob.objects.count(),
    )
    existing = CompanyAdvertisingEvidence.objects.filter(internal_note=MARKER)
    loaded_categories = set()
    for item in existing.select_related("automatic_context__brand"):
        automatic = item.automatic_context
        loaded_categories.update(
            classify_relation(
                product=automatic.product,
                keywords=automatic.keywords,
                excerpt=automatic.excerpt,
                brand=automatic.brand.brand,
                promoted_names=automatic.promoted_names,
            )
        )
    # Only reviewed source examples; do not auto-import the whole production dataset.
    reviewed = json.loads((CORPUS / "topic-analysis/category-review.json").read_text())[
        "rows"
    ]
    allowlist = {
        (row["video_id"], row["advertiser_key"]) for row in reviewed if row["expected"]
    }
    development = json.loads(
        (CORPUS / "topic-analysis/category-development-review.json").read_text()
    )
    allowlist.update((row["video_id"], row["advertiser_key"]) for row in development)
    chosen = {}
    used_videos = set()
    used_identities = set()
    now = timezone.now()
    with gzip.open(CORPUS / "videos.jsonl.gz", "rt") as stream:
        for line in stream:
            video = json.loads(line)
            if (
                video.get("type") != "video"
                or datetime.fromisoformat(video["expires_at"]) <= now
            ):
                continue
            for ad in video["advertisers"]:
                if (video["video_id"], ad["advertiser_key"]) not in allowlist:
                    continue
                if ad["source_field"] not in {"description", "creator_comment:0"}:
                    continue
                quote = minimal_quote(ad)
                original_fields = fields(ad)
                if fields(ad, quote) != original_fields or len(original_fields) != 1:
                    continue
                category = original_fields[0]
                identity = observed_identity(ad["brand"], [], video["channel_id"])
                if (
                    category not in chosen
                    and category not in loaded_categories
                    and video["video_id"] not in used_videos
                    and identity not in used_identities
                ):
                    chosen[category] = (video, ad, quote)
                    used_videos.add(video["video_id"])
                    used_identities.add(identity)
    # Missing fields stay disabled rather than inventing products.
    with transaction.atomic():
        for category, (video, ad, quote) in chosen.items():
            channel_id = video["channel_id"]
            key = observed_identity(ad["brand"], [], channel_id)
            if (
                CompanyDirectoryEntry.objects.filter(observed_identity_key=key).exists()
                or AdvertisingCandidate.objects.filter(
                    video_id=video["video_id"]
                ).exists()
            ):
                raise RuntimeError("Preview would collide with existing local evidence")
            expires = min(
                datetime.fromisoformat(video["expires_at"]),
                datetime.fromisoformat(ad["expires_at"]),
            )
            entry = CompanyDirectoryEntry.objects.create(
                name=ad["advertiser"],
                origin="YOUTUBE",
                observed_identity_key=key,
                logo_required=False,
            )
            candidate = AdvertisingCandidate.objects.create(
                video_id=video["video_id"], url=video["url"], status="REVIEWED"
            )
            VideoSnapshot.objects.create(
                candidate=candidate,
                channel_id=channel_id,
                available=True,
                paid_promotion=True,
                fetched_at=datetime.fromisoformat(video["fetched_at"]),
                expires_at=expires,
                payload=(
                    {"description": quote}
                    if ad["source_field"] == "description"
                    else {
                        "description": "",
                        "supplemental_sources": [
                            {
                                "kind": "creator_comment",
                                "text": quote,
                                "checked_at": video["creator_comments"][0][
                                    "checked_at"
                                ],
                            }
                        ],
                    }
                ),
            )
            evidence = CompanyAdvertisingEvidence.objects.create(
                entry=entry,
                candidate=candidate,
                source="YOUTUBE",
                url=video["url"],
                title=video["title"],
                channel_name=video["channel_name"],
                published_on=video["published_on"],
                checked_on=now.date(),
                internal_note=MARKER,
            )
            brand = AutomaticBrand.objects.create(
                identity_key=key,
                brand=ad["brand"],
                company=entry,
                verified_at=datetime.fromisoformat(ad["verified_at"]),
                expires_at=expires,
            )
            AutomaticEvidence.objects.create(
                evidence=evidence,
                candidate=candidate,
                brand=brand,
                product=ad["product"],
                keywords=ad["keywords"],
                excerpt=quote,
                source_field=ad["source_field"],
                promoted_names=ad["promoted_names"],
                policy_version=VERSION,
                verified_at=datetime.fromisoformat(ad["verified_at"]),
                expires_at=expires,
            )
            validate_publication(entry)
            entry.status = "PUBLISHED"
            entry.published_at = now
            entry.save(update_fields=["status", "published_at"])
        assert baseline == (
            get_user_model().objects.count(),
            Channel.objects.count(),
            CollectionJob.objects.count(),
        )
    print(
        json.dumps(
            {
                "preview_relations": existing.count(),
                "added": len(chosen),
                "fields": [row["label"] for row in CATEGORIES if row["id"] in chosen],
                "preserved_user_channel_job_counts": baseline,
            },
            ensure_ascii=False,
        )
    )


main()
