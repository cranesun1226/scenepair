import uuid
from urllib.parse import urlencode

from django.contrib.admin import AdminSite
from django.contrib.auth import get_user_model
from django.db.models import Q
from django.template.response import TemplateResponse
from django.urls import path, reverse
from django.utils import timezone


class OperationsAdminSite(AdminSite):
    site_header = "포투런 운영 센터"
    site_title = "포투런 운영"
    index_title = "운영 현황"
    index_template = "admin/operations_index.html"
    enable_nav_sidebar = True
    empty_value_display = "—"

    def has_permission(self, request):
        return super().has_permission(request) and getattr(request, "admin_verified", False)

    def login(self, request, extra_context=None):
        from accounts.admin_auth_views import login_view

        return login_view(request)

    def password_change(self, request, extra_context=None):
        from accounts.admin_security import audit, require_recent_auth

        reauth = require_recent_auth(request, self)
        if reauth is not None:
            return reauth
        response = super().password_change(request, extra_context)
        if request.method == "POST" and response.status_code == 302:
            audit("password_changed", request=request, subject=request.user.pk)
        return response

    def get_urls(self):
        from accounts.admin_auth_views import logout_view, mfa_view, reauth_view

        return [
            path("security/mfa/", mfa_view, name="security_mfa"),
            path("security/reauth/", reauth_view, name="security_reauth"),
            path("logout/", logout_view, name="logout"),
            path(
                "operations/search/",
                self.admin_view(self.search_view),
                name="operations_search",
            ),
        ] + super().get_urls()

    @staticmethod
    def _change_url(obj):
        opts = obj._meta
        return reverse(f"admin:{opts.app_label}_{opts.model_name}_change", args=[obj.pk])

    @staticmethod
    def _list_url(model, **params):
        opts = model._meta
        url = reverse(f"admin:{opts.app_label}_{opts.model_name}_changelist")
        return f"{url}?{urlencode(params)}" if params else url

    def _dashboard_context(self, request):
        from automation.models import BrandSuggestion
        from creators.models import Channel, OAuthGrant, SyncJob
        from matching.models import (
            BusinessAccount,
            CompanyDirectoryEntry,
            MatchOffer,
            Notification,
            OperationLog,
            OperatorAlert,
            Report,
            Settlement,
            Submission,
        )

        now = timezone.now()
        queues = []

        def add(permission, label, count, url, description, tone="neutral"):
            if request.user.has_perm(permission):
                queues.append(
                    {
                        "label": label,
                        "count": count,
                        "url": url,
                        "description": description,
                        "tone": tone,
                    }
                )

        add(
            "matching.view_companydirectoryentry",
            "미가입 기업 초안",
            CompanyDirectoryEntry.objects.filter(
                status="DRAFT", linked_business__isnull=True
            ).count(),
            self._list_url(CompanyDirectoryEntry, status__exact="DRAFT"),
            "기업 정보와 광고 근거를 확인하고 공개",
            "primary",
        )
        add(
            "matching.view_businessaccount",
            "광고주 상담 대기",
            BusinessAccount.objects.filter(status="WAITLIST").count(),
            self._list_url(BusinessAccount, status__exact="WAITLIST"),
            "신청 정보를 검토하고 승인 또는 보완 안내",
            "warning",
        )
        add(
            "advertiser_research.view_brandsuggestion",
            "광고주 발굴·검수",
            BrandSuggestion.objects.filter(
                Q(status__in=["NEW", "NEEDS_VIDEO", "NEEDS_COMPANY"]) | Q(recheck_required=True)
            ).count(),
            reverse("admin:advertiser_discovery"),
            "유료 광고 관계와 공식 기업 확인",
            "primary",
        )
        add(
            "matching.view_matchoffer",
            "기업 전달 대기",
            MatchOffer.objects.filter(
                closed_at=None, source="CREATOR_PITCHED", delivered_at=None
            ).count(),
            self._list_url(MatchOffer, delivered_at__isempty="1"),
            "동의한 제안과 공개 채널 정보 전달",
            "primary",
        )
        add(
            "matching.view_matchoffer",
            "후속 연락 시점 경과",
            MatchOffer.objects.filter(closed_at=None, next_update_at__lt=now).count(),
            self._list_url(MatchOffer, next_update_at__lt=now.isoformat()),
            "약속한 후속 연락 진행",
            "danger",
        )
        add(
            "matching.view_submission",
            "제출물 검수 대기",
            Submission.objects.filter(status="SUBMITTED").count(),
            self._list_url(Submission, status__exact="SUBMITTED"),
            "기획안·영상 초안의 승인 또는 수정 요청",
            "primary",
        )
        add(
            "matching.view_report",
            "신고 검토 대기",
            Report.objects.filter(status="PENDING").count(),
            self._list_url(Report, status__exact="PENDING"),
            "직접 거래 신고 내용과 관련 객체 확인",
            "danger",
        )
        add(
            "creators.view_syncjob",
            "채널 동기화 실패",
            SyncJob.objects.filter(status="FAILED").count(),
            self._list_url(SyncJob, status__exact="FAILED"),
            "오류 코드를 확인하고 안전하게 다시 수집",
            "danger",
        )
        add(
            "creators.view_channel",
            "재연결 필요 채널",
            Channel.objects.filter(status__in=["PAUSED", "REAUTH_REQUIRED"]).count(),
            self._list_url(Channel, attention="reconnect"),
            "수집 중지·권한 만료로 다시 연결해야 하는 채널",
            "warning",
        )
        add(
            "matching.view_notification",
            "알림 발송 실패",
            Notification.objects.filter(email_status="FAILED").count(),
            self._list_url(Notification, email_status__exact="FAILED"),
            "재시도 한도에 도달한 이메일 알림",
            "danger",
        )
        add(
            "matching.view_operatoralert",
            "Slack 운영 알림 실패",
            OperatorAlert.objects.filter(status="FAILED").count(),
            self._list_url(OperatorAlert, status__exact="FAILED"),
            "가입·승인 상태 알림의 발송 오류",
            "danger",
        )
        add(
            "matching.view_settlement",
            "수령 확인 대기",
            Settlement.objects.filter(status="PAID").count(),
            self._list_url(Settlement, status__exact="PAID"),
            "광고주의 지급 보고 후 인플루언서 확인 대기",
            "primary",
        )
        add(
            "creators.view_oauthgrant",
            "권한 철회 재시도",
            OAuthGrant.objects.filter(revoke_pending=True).count(),
            self._list_url(OAuthGrant, revoke_pending__exact="1"),
            "Google 권한 철회 worker 처리 상태 확인",
            "warning",
        )

        summaries = []
        if request.user.has_perm("matching.view_matchoffer"):
            summaries.append(
                {
                    "label": "진행 중 협업",
                    "value": MatchOffer.objects.filter(status="CONFIRMED", closed_at=None).count(),
                    "url": self._list_url(MatchOffer, status__exact="CONFIRMED"),
                }
            )
        if request.user.has_perm("creators.view_channel"):
            summaries.append(
                {
                    "label": "정상 연결 채널",
                    "value": Channel.objects.filter(status="CONNECTED").count(),
                    "url": self._list_url(Channel, status__exact="CONNECTED"),
                }
            )
        if request.user.has_perm("auth.view_user"):
            User = get_user_model()
            summaries.append(
                {
                    "label": "활성 회원",
                    "value": User.objects.filter(is_active=True).count(),
                    "url": self._list_url(User, is_active__exact="1"),
                }
            )

        recent_operations = []
        if request.user.has_perm("matching.view_operationlog"):
            recent_operations = list(
                OperationLog.objects.select_related("actor", "offer", "business").order_by(
                    "-created_at"
                )[:8]
            )
        return {
            "operations_queues": queues,
            "operations_summaries": summaries,
            "recent_operations": recent_operations,
            "operations_search_url": reverse("admin:operations_search"),
        }

    def index(self, request, extra_context=None):
        context = self._dashboard_context(request)
        context.update(extra_context or {})
        return super().index(request, extra_context=context)

    def search_view(self, request):
        from creators.models import Channel
        from matching.models import BusinessAccount, CompanyDirectoryEntry, MatchOffer

        query = request.GET.get("q", "").strip()
        results = []

        def append(kind, items, subtitle):
            for item in items:
                results.append(
                    {
                        "kind": kind,
                        "title": str(item),
                        "subtitle": subtitle(item),
                        "url": self._change_url(item),
                    }
                )

        if len(query) >= 2:
            if request.user.has_perm("matching.view_companydirectoryentry"):
                append(
                    "광고주 기업",
                    CompanyDirectoryEntry.objects.filter(
                        Q(name__icontains=query) | Q(website__icontains=query)
                    ).order_by("-updated_at")[:8],
                    lambda item: (
                        "가입 계정 연결" if item.linked_business_id else item.get_status_display()
                    ),
                )
            User = get_user_model()
            if request.user.has_perm("auth.view_user"):
                append(
                    "회원",
                    User.objects.filter(
                        Q(username__icontains=query)
                        | Q(first_name__icontains=query)
                        | Q(email__icontains=query)
                    ).order_by("-date_joined")[:8],
                    lambda item: "활성" if item.is_active else "비활성",
                )
            if request.user.has_perm("matching.view_businessaccount"):
                append(
                    "광고주",
                    BusinessAccount.objects.filter(
                        Q(name__icontains=query)
                        | Q(representative__icontains=query)
                        | Q(contact_email__icontains=query)
                    ).order_by("-updated_at")[:8],
                    lambda item: item.get_status_display(),
                )
            if request.user.has_perm("creators.view_channel"):
                append(
                    "유튜브 채널",
                    Channel.objects.select_related("user")
                    .filter(
                        Q(youtube_id__icontains=query)
                        | Q(metadata__title__icontains=query)
                        | Q(user__username__icontains=query)
                    )
                    .order_by("-created_at")[:8],
                    lambda item: item.get_status_display(),
                )
            if request.user.has_perm("matching.view_matchoffer"):
                try:
                    offer_id = uuid.UUID(query)
                except (TypeError, ValueError, AttributeError):
                    offer_id = None
                offers = MatchOffer.objects.select_related("advertiser", "channel")
                if offer_id:
                    append(
                        "협업 제안",
                        offers.filter(pk=offer_id),
                        lambda item: item.get_status_display(),
                    )

        context = {
            **self.each_context(request),
            "title": "통합 검색",
            "query": query,
            "results": results,
            "has_query": len(query) >= 2,
            "available_apps": self.get_app_list(request),
        }
        request.current_app = self.name
        return TemplateResponse(request, "admin/operations_search.html", context)
