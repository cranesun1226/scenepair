from rest_framework.permissions import BasePermission

from accounts.models import AccountProfile
from accounts.services.consents import has_current_consents
from accounts.services.session import authenticated_profile


class IsActiveAdvertiser(BasePermission):
    message = "광고주 로그인이 필요합니다."
    code = "AUTH_REQUIRED"

    def has_permission(self, request, view):
        profile = authenticated_profile(request)
        if not profile:
            return False
        if profile.status != AccountProfile.Status.ACTIVE:
            self.message = {
                AccountProfile.Status.PENDING_SIGNUP: "가입을 완료해주세요.",
                AccountProfile.Status.SUSPENDED: "이용이 제한된 계정입니다.",
                AccountProfile.Status.REAUTH_REQUIRED: "카카오 계정을 다시 연결해주세요.",
                AccountProfile.Status.WITHDRAWAL_PENDING: "탈퇴를 처리하고 있습니다.",
            }.get(profile.status, "이용할 수 없는 계정입니다.")
            return False
        if not has_current_consents(request.user):
            self.message = "최신 필수 약관에 동의해주세요."
            return False
        return True
