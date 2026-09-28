"""scripts/test-production 전용 합성 데이터. 외부 API·메일을 사용하지 않는다."""

import os
from datetime import timedelta
from io import BytesIO

from django.contrib.auth import get_user_model
from django.utils import timezone
from PIL import Image

from creators.models import Channel, CreatorProfile, MetricSnapshot
from matching.models import (
    BusinessAccount,
    BusinessLogo,
    CollaborationPrice,
    CollaborationProfile,
    CompanyDirectoryEntry,
    MatchOffer,
    Message,
    RoomFile,
    RoomReadCursor,
)

assert os.environ.get("SMOKE_PROJECT", "").startswith("porturun-smoke-")
stage = os.environ["SMOKE_FIXTURE_STAGE"]
now = timezone.now()
if stage == "accounts":
    business_user = get_user_model().objects.create(username="smoke-business")
    creator = get_user_model().objects.create(username="smoke-creator")
    business = BusinessAccount.objects.create(
        user=business_user, name="합성 승인 기업", website="https://example.test",
        status="REVIEW_APPROVED", consented_at=now,
    )
    logo = BytesIO()
    Image.new("RGB", (1, 1), "white").save(logo, format="WEBP")
    BusinessLogo.objects.create(business=business, content=logo.getvalue())
    CreatorProfile.objects.create(user=creator, consented_at=now)
    channel = Channel.objects.create(
        user=creator, youtube_id="smoke-channel", metadata={"title": "합성 채널"},
        avg_views=10000, next_sync_at=now + timedelta(days=30),
    )
    profile = CollaborationProfile.objects.create(
        channel=channel, consented_at=now, analytics_consented_at=now,
        analytics_consent_version="discovery-v1",
    )
    for code, amount in [("BRANDED", 2000000), ("PLANNED", 1000000), ("SIMPLE", 500000), ("SHORTS", 300000)]:
        CollaborationPrice.objects.create(profile=profile, ppl_type=code, amount=amount)
    MetricSnapshot.objects.create(channel=channel, report="summary", period=90, payload={"status": "AVAILABLE", "rows": [{"views": 10000}]}, collected_at=now)
elif stage == "offers":
    advertiser = CompanyDirectoryEntry.objects.get(name="합성 승인 기업")
    channel = Channel.objects.get(youtube_id="smoke-channel")
    offer = MatchOffer.objects.create(
        advertiser=advertiser, channel=channel, status="APPLIED", source="CREATOR_PITCHED",
        ppl_type="SIMPLE", creator_fee=500000, idea="합성 콘텐츠", available_schedule="다음 달",
        delivery_consented_at=now, shared_fields=["summary"], share_consented_at=now,
    )
    message = Message.objects.create(offer=offer, author=channel.user, side="creator", text="합성 대화")
    RoomReadCursor.objects.create(offer=offer, user=channel.user, last_read_id=message.pk)
    RoomFile.objects.create(offer=offer, message=message, uploader=channel.user, filename="smoke.txt", content_type="text/plain", content=b"smoke", size=5)
elif stage == "assert":
    offer = MatchOffer.objects.get(idea="합성 콘텐츠")
    assert offer.advertiser.name == "합성 승인 기업"
    assert offer.messages.get().text == "합성 대화"
    assert offer.read_cursors.get().last_read_id == offer.messages.get().pk
    assert bytes(offer.files.get().content) == b"smoke"
    assert CollaborationPrice.objects.count() == 4
else:
    raise AssertionError("알 수 없는 합성 데이터 단계")
