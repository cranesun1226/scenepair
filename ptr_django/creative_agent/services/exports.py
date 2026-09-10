import io
import json
import zipfile

from creative_agent.models import CreativeAsset, CreativeSource

from .assets import store_asset
from .storage import read_bytes


def json_bytes(value):
    return json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True).encode()


def build_export(registration):
    existing = registration.project.assets.filter(
        kind=CreativeAsset.Kind.EXPORT,
        status=CreativeAsset.Status.READY,
        metadata__registration_snapshot_hash=registration.snapshot_hash,
    ).first()
    if existing:
        return existing, False
    approval = registration.approval
    revision = approval.revision
    final_asset = revision.final_asset
    if not final_asset or final_asset.status != CreativeAsset.Status.READY:
        raise ValueError("APPROVAL_STALE")
    thumbnail = final_asset.variants.filter(
        kind=CreativeAsset.Kind.THUMBNAIL, status=CreativeAsset.Status.READY
    ).first()
    sources = CreativeSource.objects.filter(id__in=revision.source_ids).values(
        "id", "title", "final_url", "requested_url", "excerpt", "fetched_at"
    )
    payload = approval.snapshot["payload"]
    blockers = []
    if not registration.destination_url:
        blockers.append("destination_url")
    campaign = {
        "schema_version": 1,
        "project_id": str(registration.project_id),
        "approval_id": str(approval.id),
        "snapshot_hash": registration.snapshot_hash,
        "product_id": str(registration.project.product_id) if registration.project.product_id else None,
        "destination": {
            "mode": registration.destination_mode,
            "url": registration.destination_url or None,
        },
        "strategy": payload["strategy"],
        "sources": [
            {
                "id": str(item["id"]),
                "title": item["title"],
                "url": item["final_url"] or item["requested_url"],
                "excerpt": item["excerpt"][:600],
                "fetched_at": item["fetched_at"].isoformat(),
            }
            for item in sources
        ],
        "rights_attested_at": (
            registration.project.rights_attested_at.isoformat()
            if registration.project.rights_attested_at
            else None
        ),
        "registration_blockers": blockers,
    }
    guide = """# 포투런 AI 광고 소재 사용안내

이 패키지는 포투런의 전달 형식이며 Meta의 원클릭 import 규격이 아닙니다.
`creative.png`와 화면에서 승인한 파일은 같은 바이트입니다. 등록 전에 제품 정보, 가격, 이미지 사용 권리와 목적지를 다시 확인하세요.
Meta 자동 등록을 사용하더라도 Campaign, Ad Set, Ad는 모두 PAUSED 상태로 생성됩니다.
"""
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("creative.png", read_bytes(final_asset.storage_key))
        if thumbnail:
            archive.writestr("thumbnail.png", read_bytes(thumbnail.storage_key))
        archive.writestr(
            "copy.json",
            json_bytes({"schema_version": 1, "copy": payload["copy"], "image_copy": payload["image_copy"]}),
        )
        archive.writestr("campaign-draft.json", json_bytes(campaign))
        archive.writestr("사용안내.md", guide.encode())
    asset = store_asset(
        registration.project,
        output.getvalue(),
        kind=CreativeAsset.Kind.EXPORT,
        usage=CreativeAsset.Usage.CREATIVE_ALLOWED,
        rights_basis=CreativeAsset.RightsBasis.GENERATED,
        mime_type="application/zip",
        metadata={
            "registration_id": str(registration.id),
            "registration_snapshot_hash": registration.snapshot_hash,
        },
    )
    return asset, True
