"""Exercise real Caddy/gateway/Django cookies; providers are isolated fixtures."""

import email
from email import policy
from http.client import HTTPSConnection
from http.cookies import SimpleCookie
import json
import os
from pathlib import Path
import re
import ssl
import subprocess
import time
from urllib.parse import urlsplit

project = os.environ["DEPLOY_PROJECT"]
assert project.startswith("porturun-smoke-")
port = os.environ.get("SMOKE_HTTPS_PORT", "19443")
backend = f"{project}-{os.environ['DEPLOY_SLOT']}-django-1"
mail_file = Path(os.environ["SMOKE_AUTH_MAIL_FILE"])
password = "Synthetic!SignupSmoke981"
content = json.loads(Path("ptr_django/compliance/content.json").read_text())
legal = {
    key: {"accepted": True, "version": doc["version"], "hash": doc["hash"]}
    for key, doc in content["documents"].items()
    if key in ("terms", "age")
}


def shell(source):
    result = subprocess.run(
        ["docker", "exec", "-i", backend, "python", "manage.py", "shell", "--no-imports"],
        input=source, text=True, capture_output=True, check=True,
    )
    return result.stdout.strip()


class Browser:
    def __init__(self):
        self.cookies = {}

    def request(self, host, path, data=None, csrf=None, expected=200):
        connection = HTTPSConnection("localhost", int(port), context=ssl._create_unverified_context())
        headers = {"Host": f"{host}:{port}", "Origin": f"https://{host}:{port}"}
        cookies = self.cookies.setdefault(host, {})
        headers["Cookie"] = "; ".join(f"{key}={value}" for key, value in cookies.items())
        if csrf:
            headers["X-CSRFToken"] = csrf
        body = json.dumps(data) if data is not None else None
        if body is not None:
            headers["Content-Type"] = "application/json"
        time.sleep(0.15)  # Stay below the actual gateway rate limit.
        connection.request("POST" if body is not None else "GET", path, body, headers)
        response = connection.getresponse()
        assert response.status == expected, (host, path.split("?")[0], response.status, expected)
        for key, value in response.getheaders():
            if key.lower() == "set-cookie":
                parsed = SimpleCookie(value)
                for name, cookie in parsed.items():
                    assert not cookie["domain"], name
                    # Django omits Secure/HttpOnly on an expired deletion cookie.
                    if cookie["max-age"] != "0":
                        assert cookie["secure"], name
                        if "session" in name:
                            assert cookie["httponly"], name
                    if cookie["max-age"] == "0":
                        cookies.pop(name, None)
                    else:
                        cookies[name] = cookie.value
        raw = response.read()
        location = response.getheader("Location")
        connection.close()
        return json.loads(raw) if raw.startswith(b"{") else raw, location

    def enter_console(self, role):
        host = "localhost" if role == "creator" else "advertiser.localhost"
        _, location = self.request(host, "/api/auth/entry/start/", expected=302)
        for _ in range(2):
            url = urlsplit(location)
            _, location = self.request(url.hostname, url.path + "?" + url.query, expected=302)
        self.request(url.hostname, url.path + "?" + url.query, expected=400)
        stamp = urlsplit(location)
        assert stamp.hostname == "localhost" and stamp.path == "/stamp"
        _, location = self.request(stamp.hostname, stamp.path + "?" + stamp.query, expected=302)
        destination = urlsplit(location)
        assert destination.hostname == host and destination.path == "/"
        session_path = "/api/auth/me/" if role == "creator" else "/api/business/auth/me/"
        session, _ = self.request(host, session_path)
        assert session["user"] and session["unified_auth"]
        # API authentication alone misses SSR redirects on the internal HTTP hop.
        _, location = self.request(host, "/", expected=307)
        assert urlsplit(location).path == "/console"
        html, _ = self.request(host, "/console")
        assert isinstance(html, bytes)
        assert "광고주로 시작하기".encode() not in html
        assert "인플루언서로 시작하기".encode() not in html
        hub, _ = self.request(host, "/api/entry/me/")
        assert not hub["destinations"]
        other = "advertiser.localhost" if role == "creator" else "localhost"
        other_path = "/api/business/auth/me/" if role == "creator" else "/api/auth/me/"
        other_session, _ = self.request(other, other_path)
        assert not other_session["user"]
        logout = "/api/auth/logout/" if role == "creator" else "/api/business/auth/logout/"
        self.request(host, logout, {}, session["csrf_token"])
        logged_out, _ = self.request(host, session_path)
        assert not logged_out["user"]


for provider in ("email", "kakao"):
    for role in ("creator", "business"):
        if (role == "creator") != (provider == "kakao"):
            continue
        browser = Browser()
        entry_host = "localhost" if role == "creator" else "advertiser.localhost"
        entry_cookie = "porturun_entry_session" if role == "creator" else "porturun_business_entry_session"
        home, _ = browser.request(entry_host, "/")
        assert ("인플루언서로 시작하기" if role == "creator" else "광고주로 시작하기") in home.decode()
        state, _ = browser.request(entry_host, "/api/entry/me/")
        csrf = state["csrf_token"]
        forbidden = "/api/entry/email/start/" if role == "creator" else "/api/entry/kakao/start/"
        browser.request(entry_host, forbidden, {}, csrf, expected=403)
        browser.request(entry_host, "/api/entry/role/", {"role": role}, expected=403)
        if provider == "email":
            address = f"auth-smoke-{role}@example.com"
            browser.request(entry_host, "/api/entry/email/start/", {"email": address}, csrf)
            message = email.message_from_string(json.loads(mail_file.read_text())[address], policy=policy.default)
            code = re.search(r"(?<!\d)\d{6}(?!\d)", message.get_body(preferencelist=("plain",)).get_content()).group()
            browser.request(entry_host, "/api/entry/email/verify/", {"code": code}, csrf)
            browser.request(entry_host, "/api/entry/email/password/", {"password": password}, csrf)
        else:
            # Supply only the provider-confirmed identity; signup and bridge use real HTTP.
            browser.request(entry_host, "/api/entry/kakao/start/", {}, csrf, expected=302)
            session_key = browser.cookies[entry_host][entry_cookie]
            subject = f"synthetic-auth-smoke-{role}"
            shell(f'''
from importlib import import_module
from django.conf import settings
from django.utils import timezone
from datetime import timedelta
from accounts.models import EntryAttempt
s = import_module(settings.SESSION_ENGINE).SessionStore({session_key!r})
a = EntryAttempt.objects.create(role={role!r}, kakao_subject={subject!r}, expires_at=timezone.now()+timedelta(minutes=15))
s["entry_attempt"] = str(a.pk)
s.save()
''')
        other_role = "business" if role == "creator" else "creator"
        browser.request(entry_host, "/api/entry/role/", {"role": other_role}, csrf, expected=400)
        browser.request(entry_host, "/api/entry/complete/", {}, csrf, expected=400)
        completed, _ = browser.request(entry_host, "/api/entry/complete/", {"legal_acceptances": legal}, csrf)
        assert completed["step"] == "authenticated"
        browser.enter_console(role)
        state, _ = browser.request(entry_host, "/api/entry/me/")
        csrf = state["csrf_token"]
        if provider == "email":
            browser.request(entry_host, "/api/entry/email/start/", {"email": address}, csrf)
            state, _ = browser.request(entry_host, "/api/entry/email/", {"email": address, "password": password}, csrf)
            assert state["step"] == "authenticated"
        else:
            # Equivalent to a successful provider response for the same Kakao subject.
            browser.request(entry_host, "/api/entry/kakao/start/", {}, csrf, expected=302)
            session_key = browser.cookies[entry_host][entry_cookie]
            shell(f'''
from importlib import import_module
from accounts.models import KakaoIdentity
from django.conf import settings
u = KakaoIdentity.objects.get(subject_hash={subject!r}).user
s = import_module(settings.SESSION_ENGINE).SessionStore({session_key!r})
s["_auth_user_id"] = str(u.pk)
s["_auth_user_backend"] = settings.AUTHENTICATION_BACKENDS[0]
s["_auth_user_hash"] = u.get_session_auth_hash()
s.save()
''')
        browser.enter_console(role)
        _, legacy = browser.request("influencer.localhost", "/?tab=channel", expected=307)
        assert legacy == f"https://localhost:{port}/?tab=channel"
        print(f"통합 인증 HTTPS 가입·로그아웃·재로그인·역할 쿠키 분리 통과: {provider} {role}")

assert shell('''
from accounts.models import VerifiedPhone
from matching.models import ContactPreference
assert not VerifiedPhone.objects.exists()
assert not ContactPreference.objects.filter(user__username__startswith="member_").exclude(phone="").exists()
print("ok")
''') == "ok"

# Gunicorn's access-logformat is not used by Uvicorn's ASGI access logger.
# Check the running production image, without ever printing request log bodies.
Browser().request("localhost", "/api/health/?code=synthetic-access-log-canary")
for _ in range(20):
    logs = subprocess.run(
        ["docker", "logs", "--since", "1m", backend],
        text=True, capture_output=True, check=True,
    )
    access = logs.stdout + logs.stderr
    assert "synthetic-access-log-canary" not in access, "ASGI request query was logged"
    if re.search(r"^GET 200$", access, re.MULTILINE):
        break
    time.sleep(0.1)
else:
    raise AssertionError("Production ASGI access log was not verified")
print("운영 ASGI 접근 로그 보호 통과: HTTP 메서드·상태만 기록, 쿼리·요청 원문 제외")
