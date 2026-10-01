"""제한 복구의 공개 조회와 인증된 개인정보 정리 예외를 실제 HTTPS로 확인한다."""
import os
import ssl
import time
import urllib.error
import urllib.request
from urllib.parse import urlencode


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


opener = urllib.request.build_opener(
    NoRedirect(), urllib.request.HTTPSHandler(context=ssl._create_unverified_context()),
)
port = os.environ.get("SMOKE_HTTPS_PORT", "19443")
for host in ("localhost", "influencer.localhost", "advertiser.localhost"):
    for method, path, status in (
        ("GET", "/", 200), ("GET", "/api/health/", 200),
        ("HEAD", "/api/health/", 200),
        ("GET", "/api/legal/", 200),
        ("GET", "/api/auth/kakao/callback/?state=synthetic&code=synthetic", 404 if host == "localhost" else 302),
        ("GET", "/api/auth/google/callback/?state=synthetic&code=synthetic", 302 if host == "influencer.localhost" else 404),
        ("GET", "/api/auth/kakao/unlink/?user_id=1", 401),
        ("GET", "/api/webhooks/kakao/unlink/?user_id=1", 401),
        ("POST", "/api/auth/kakao/unlink/", 401),
        ("POST", "/api/webhooks/kakao/unlink/", 401),
        ("PUT", "/api/auth/kakao/unlink/", 503),
        ("GET", "/api/auth/kakao/unlink/extra/", 503),
        ("GET", "/api/auth/kakao/unlink", 503),
        ("POST", "/api/auth/kakao/callback/", 503),
        ("POST", "/api/auth/google/callback/", 503),
        ("GET", "/api/business/auth/kakao/callback/", 503),
        ("GET", "/api/business/auth/verify-email/?uid=synthetic&token=synthetic", 503),
        ("HEAD", "/api/auth/google/callback/", 503),
        ("OPTIONS", "/api/auth/kakao/unlink/", 503),
        ("GET", "/api/auth/%6bakao/callback/", 404 if host == "localhost" else 302),
        ("GET", "/api/business/credits/wallet/", 503),
        ("GET", "/api/business/creator-channels/", 503),
        ("GET", "/api/matching/inquiries/", 503),
        ("GET", "/api/future-state-changing-read/", 503),
        ("GET", "/vhxnfjsqnwkehlwk!/login/", 503),
        ("GET", "/vhxnfjsqnwkehlwk!/advertiser_research/brandsuggestion/discover/", 503),
        ("GET", "/%76hxnfjsqnwkehlwk%21/login/", 503),
        ("GET", "//vhxnfjsqnwkehlwk!/login/", 503),
        ("GET", "/api/../vhxnfjsqnwkehlwk!/login/", 503),
        ("GET", "/admin/login/", 503), ("GET", "/internal/advertiser-research/v1/approval/", 503),
        ("POST", "/api/health/", 503), ("PUT", "/api/health/", 503),
        ("PATCH", "/api/health/", 503), ("DELETE", "/api/health/", 503),
        ("POST", "/vhxnfjsqnwkehlwk!/matching/companydirectoryentry/", 503),
    ):
        # Respect the real nginx 10r/s limit; never disable or bypass its controls.
        time.sleep(0.12)
        request = urllib.request.Request(
            f"https://localhost:{port}{path}", method=method,
            headers={"Host": f"{host}:{port}"},
        )
        try:
            response = opener.open(request, timeout=20)
        except urllib.error.HTTPError as exc:
            response = exc
        with response:
            assert response.code == status, (host, method, path, response.code)
            if status == 503 and method == "GET" and path.startswith("/api/") and "/../" not in path:
                assert "이 API는 잠시 중지됩니다." in response.read().decode(), (host, path)
    request = urllib.request.Request(
        f"https://localhost:{port}/", headers={"Host": f"{host}:{port}", "Upgrade": "websocket"},
    )
    try:
        opener.open(request, timeout=20)
    except urllib.error.HTTPError as exc:
        assert exc.code == 503
    else:
        raise AssertionError("복구 경로에서 protocol upgrade가 허용됨")
    if os.environ.get("SMOKE_UNLINK_FIXTURE") == "1":
        for path in ("/api/auth/kakao/unlink/", "/api/webhooks/kakao/unlink/"):
            for method, subject in (("GET", "701"), ("POST", "702")):
                for params, expected in (
                    ({"app_id": "wrong", "user_id": subject}, 400),
                    ({"app_id": "synthetic-recovery-app", "user_id": "invalid"}, 400),
                    ({"app_id": "synthetic-recovery-app", "user_id": subject}, 200),
                    ({"app_id": "synthetic-recovery-app", "user_id": subject}, 200),
                ):
                    time.sleep(0.12)
                    encoded = urlencode(params).encode()
                    request = urllib.request.Request(
                        f"https://localhost:{port}{path}" + ("?" + encoded.decode() if method == "GET" else ""),
                        data=encoded if method == "POST" else None, method=method,
                        headers={"Host": f"{host}:{port}", "Authorization": "KakaoAK synthetic-recovery-admin",
                                 "Content-Type": "application/x-www-form-urlencoded"},
                    )
                    try:
                        response = opener.open(request, timeout=20)
                    except urllib.error.HTTPError as exc:
                        response = exc
                    with response:
                        assert response.code == expected, (host, path, method, response.code, expected)
                        assert response.headers["Cache-Control"] == "no-store"
print("제한 HTTPS 복구 통과: 공개 조회 유지, 정확한 unlink 인증 실패401/OAuth 잘못된 state 거절, 미허용 API·Admin·내부·일반 쓰기·upgrade503")
