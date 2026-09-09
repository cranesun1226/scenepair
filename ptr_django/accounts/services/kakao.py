import json
from dataclasses import dataclass
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from django.conf import settings


class KakaoError(Exception):
    def __init__(self, code, message="카카오 인증을 완료하지 못했습니다.", provider_code=None):
        super().__init__(message)
        self.code = code
        self.provider_code = provider_code


@dataclass(frozen=True)
class KakaoIdentity:
    subject: str


class KakaoClient:
    token_url = "https://kauth.kakao.com/oauth/token"
    user_url = "https://kapi.kakao.com/v2/user/me"
    unlink_url = "https://kapi.kakao.com/v1/user/unlink"

    def _request(self, request):
        try:
            with urlopen(request, timeout=10) as response:
                return response.status, json.loads(response.read(64_000))
        except HTTPError as exc:
            provider_code = None
            try:
                provider_code = json.loads(exc.read(64_000)).get("code")
            except (OSError, json.JSONDecodeError, UnicodeDecodeError):
                pass
            raise KakaoError(f"provider_http_{exc.code}", provider_code=provider_code) from exc
        except (URLError, TimeoutError, json.JSONDecodeError) as exc:
            raise KakaoError("provider_unavailable") from exc

    def identify(self, code):
        redirect_uri = f"{settings.PUBLIC_SITE_URL}/api/auth/kakao/callback/"
        payload = {
            "grant_type": "authorization_code",
            "client_id": settings.KAKAO_REST_API_KEY,
            "redirect_uri": redirect_uri,
            "code": code,
            "client_secret": settings.KAKAO_CLIENT_SECRET,
        }
        request = Request(
            self.token_url,
            data=urlencode(payload).encode(),
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            method="POST",
        )
        _, token_data = self._request(request)
        access_token = token_data.get("access_token")
        if not isinstance(access_token, str) or not access_token:
            raise KakaoError("provider_invalid_response")
        user_request = Request(
            self.user_url,
            headers={"Authorization": f"Bearer {access_token}"},
            method="GET",
        )
        _, user_data = self._request(user_request)
        subject = user_data.get("id")
        if isinstance(subject, bool) or not isinstance(subject, (int, str)):
            raise KakaoError("provider_invalid_response")
        subject = str(subject)
        if not subject.isdecimal() or int(subject) <= 0:
            raise KakaoError("provider_invalid_response")
        return KakaoIdentity(subject=subject)

    def unlink(self, subject):
        request = Request(
            self.unlink_url,
            data=urlencode({"target_id_type": "user_id", "target_id": subject}).encode(),
            headers={
                "Authorization": f"KakaoAK {settings.KAKAO_ADMIN_KEY}",
                "Content-Type": "application/x-www-form-urlencoded;charset=utf-8",
            },
            method="POST",
        )
        _, data = self._request(request)
        if str(data.get("id")) != str(subject):
            raise KakaoError("provider_invalid_response")
        return True
