from rest_framework.throttling import SimpleRateThrottle


class FixedWindowThrottle(SimpleRateThrottle):
    rate = "fixed"
    num_requests = 1
    duration = 60

    def __init__(self):
        # 설정 문자열의 분 단위 제약 없이 명세의 10분 창을 그대로 사용한다.
        self.history = None


class IpThrottle(FixedWindowThrottle):
    def get_cache_key(self, request, view):
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}


class OAuthStartIpThrottle(IpThrottle):
    scope = "oauth_start_ip"
    num_requests = 20
    duration = 600


class OAuthStartBrowserThrottle(FixedWindowThrottle):
    scope = "oauth_start_browser"
    num_requests = 10
    duration = 600

    def get_cache_key(self, request, view):
        browser = request.COOKIES.get("ptr_oauth_browser")
        if not browser:
            return None
        return self.cache_format % {"scope": self.scope, "ident": browser}


class OAuthCallbackIpThrottle(IpThrottle):
    scope = "oauth_callback_ip"
    num_requests = 60
    duration = 600


class SignupSessionThrottle(FixedWindowThrottle):
    scope = "signup_session"
    num_requests = 10
    duration = 600

    def get_cache_key(self, request, view):
        if not request.session.session_key:
            return None
        return self.cache_format % {
            "scope": self.scope,
            "ident": request.session.session_key,
        }


class AuthenticatedAccountThrottle(FixedWindowThrottle):
    def get_cache_key(self, request, view):
        if not request.user.is_authenticated:
            return None
        return self.cache_format % {
            "scope": self.scope,
            "ident": request.user.pk,
        }


class ProductSubmissionAccountThrottle(AuthenticatedAccountThrottle):
    scope = "product_submission_account"
    num_requests = 10
    duration = 3_600


class ProductSubmissionIpThrottle(IpThrottle):
    scope = "product_submission_ip"
    num_requests = 30
    duration = 3_600


class OwnershipClaimAccountThrottle(AuthenticatedAccountThrottle):
    scope = "ownership_claim_account"
    num_requests = 5
    duration = 86_400

    def get_cache_key(self, request, view):
        if request.method != "POST":
            return None
        return super().get_cache_key(request, view)
