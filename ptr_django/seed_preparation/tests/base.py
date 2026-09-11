import uuid

from django.contrib.auth import get_user_model
from django.utils import timezone

from accounts.models import AccountProfile, AdvertiserAccount, ConsentAcceptance, ConsentDocument


class SeedApiMixin:
    def create_advertiser(self, username, *, enabled=True):
        user = get_user_model().objects.create_user(username)
        AccountProfile.objects.create(
            user=user,
            status=AccountProfile.Status.ACTIVE,
            display_name=username,
            signup_completed_at=timezone.now(),
        )
        advertiser = AdvertiserAccount.objects.create(
            owner_user=user, seed_preparation_enabled=enabled
        )
        for document in ConsentDocument.objects.all():
            ConsentAcceptance.objects.create(
                user=user, document=document, source=ConsentAcceptance.Source.SIGNUP
            )
        return user, advertiser

    def login(self, user):
        self.client.force_login(user)
        session = self.client.session
        session["auth_version"] = user.account_profile.auth_version
        session["authenticated_at"] = timezone.now().isoformat()
        session["last_seen_at"] = timezone.now().isoformat()
        session.save()
        return self.client.get("/api/auth/csrf/").data["csrf_token"]

    def mutate(self, method, path, data, *, version=None, key=None):
        headers = {
            "HTTP_IDEMPOTENCY_KEY": str(key or uuid.uuid4()),
            "HTTP_X_CSRFTOKEN": self.csrf,
            "HTTP_ORIGIN": "http://localhost:3100",
        }
        if version is not None:
            headers["HTTP_IF_MATCH"] = f'"{version}"'
        return getattr(self.client, method)(path, data, format="json", **headers)

    def seed_payload(self, suffix="one"):
        return {
            "url": f"https://example.com/{suffix}",
            "manual_input": {
                "product_name": f"Seed 제품 {suffix}",
                "provider_name": "예시 제공자",
                "description": "반복 업무를 정리하는 디지털 서비스입니다.",
                "target_audience": "작은 팀 운영자",
                "benefits": ["한 화면에서 업무를 정리합니다."],
            },
            "rights_attested": True,
            "rights_notice_version": "creative-assets-2026-09.v1",
        }
