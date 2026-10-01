"""합성 옛 backend로 복구해도 공개 조회만 전달되는지 실제 HTTPS로 확인한다."""
import os
import ssl
import urllib.error
import urllib.request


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
        ("GET", "/api/auth/kakao/callback/?state=synthetic&code=synthetic", 503),
        ("GET", "/api/auth/google/callback/?state=synthetic&code=synthetic", 503),
        ("GET", "/api/auth/kakao/unlink/?user_id=1", 503),
        ("GET", "/api/webhooks/kakao/unlink/?user_id=1", 503),
        ("GET", "/api/business/auth/kakao/callback/", 503),
        ("GET", "/api/business/auth/verify-email/?uid=synthetic&token=synthetic", 503),
        ("HEAD", "/api/auth/google/callback/", 503),
        ("OPTIONS", "/api/auth/kakao/unlink/", 503),
        ("GET", "/api/auth/%6bakao/callback/", 503),
        ("GET", "//api/auth/google/callback/", 503),
        ("GET", "/api/health/../auth/kakao/callback/", 503),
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
print("제한 HTTPS 복구 통과: 세 호스트 페이지/health/법적 문서 GET 유지, 변이·미허용 API GET/HEAD/OPTIONS·Admin/내부/쓰기/upgrade 503")
