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
    request = urllib.request.Request(
        f"https://localhost:{port}/", headers={"Host": f"{host}:{port}", "Upgrade": "websocket"},
    )
    try:
        opener.open(request, timeout=20)
    except urllib.error.HTTPError as exc:
        assert exc.code == 503
    else:
        raise AssertionError("복구 경로에서 protocol upgrade가 허용됨")
print("읽기 전용 HTTPS 복구 통과: 세 호스트 공개 GET/HEAD 유지, Admin/내부/쓰기/upgrade 503")
