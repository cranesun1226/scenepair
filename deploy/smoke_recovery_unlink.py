"""Run only in the isolated smoke DB: seed/check real old-runtime unlink cleanup."""
import hashlib
import json
import os
from datetime import timedelta
from importlib import import_module
from pathlib import Path

from accounts import kakao
from accounts.models import KakaoIdentity
from creators.models import Channel, CreatorProfile, OAuthGrant, PendingConnection
from django.apps import apps
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.sessions.models import Session
from django.core.cache import caches
from django.utils import timezone
from matching.models import (
    AdvertisingCandidate,
    CompanyAdvertisingEvidence,
    CompanyDirectoryEntry,
    ContactPreference,
)

# This fixture runs inside both historical and consolidated backend images.
BrandSuggestion = apps.get_model("advertiser_research", "BrandSuggestion")

assert os.environ["SMOKE_PROJECT"].startswith("porturun-smoke-")
assert settings.KAKAO_ADMIN_KEY == "synthetic-recovery-admin"
stage = os.environ["SMOKE_UNLINK_STAGE"]
marker = Path("/tmp/porturun-smoke-unlink-ads.sha256")


def advertiser_hash():
    data = {model._meta.label: list(model.objects.order_by("pk").values()) for model in (
        AdvertisingCandidate, BrandSuggestion, CompanyDirectoryEntry, CompanyAdvertisingEvidence,
    )}
    return hashlib.sha256(json.dumps(data, sort_keys=True, default=str).encode()).hexdigest()


store_class = import_module(settings.SESSION_ENGINE).SessionStore
cache = caches[settings.SESSION_CACHE_ALIAS]
for subject in (701, 702):
    username = f"synthetic-recovery-unlink-{subject}"
    key = f"syntheticrecoveryunlinksession{subject:03d}"
    if stage == "seed":
        user = get_user_model().objects.create_user(username=username)
        CreatorProfile.objects.create(user=user, consented_at=timezone.now())
        KakaoIdentity.objects.create(user=user, subject_hash=kakao.subject_hash(subject))
        grant = OAuthGrant.objects.create(user=user, subject=username, scopes=[],
            access_encrypted="synthetic-encrypted", expires_at=timezone.now() + timedelta(days=1))
        Channel.objects.create(user=user, grant=grant, youtube_id=username,
            metadata={"title": "삭제되어야 할 합성 원문"}, next_sync_at=timezone.now() + timedelta(days=1))
        PendingConnection.objects.create(user=user, payload_encrypted="synthetic-encrypted", expires_at=timezone.now())
        ContactPreference.objects.create(user=user, email="synthetic@example.test", phone="synthetic",
            email_verified=True, email_enabled=True)
        store = store_class()
        store["_auth_user_id"] = str(user.pk)
        store._session_key = key
        store.save(must_create=True)
        cache.set(store.cache_key, dict(store.items()), timeout=600)
        assert Session.objects.filter(session_key=key).exists()
        assert cache.get(store.cache_key)["_auth_user_id"] == str(user.pk)
    elif stage == "check":
        user = get_user_model().objects.get(username=username)
        identity = KakaoIdentity.objects.get(user=user)
        assert not identity.linked and identity.unlinked_at and user.is_active
        assert not Channel.objects.filter(user=user).exists()
        assert not PendingConnection.objects.filter(user=user).exists()
        grant = OAuthGrant.objects.get(user=user)
        assert not grant.active and grant.revoke_pending
        contact = ContactPreference.objects.get(user=user)
        assert not contact.email and not contact.phone and not contact.email_enabled and not contact.email_verified
        assert not Session.objects.filter(session_key=key).exists()
        assert cache.get(store_class(session_key=key).cache_key) is None
    else:
        raise AssertionError(stage)
if stage == "seed":
    marker.write_text(advertiser_hash())
else:
    assert marker.read_text() == advertiser_hash(), "unlink changed advertiser records"
    get_user_model().objects.filter(username__in=[f"synthetic-recovery-unlink-{i}" for i in (701, 702)]).delete()
    marker.unlink()
print(f"합성 unlink {stage}: 광고주 지문 유지, 실제 세션·채널·연락처 정리/철회 대기 검증")
