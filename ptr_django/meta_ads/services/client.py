import json
import re
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from django.conf import settings

ID_PATTERN = re.compile(r"^[0-9]{1,64}$")


class MetaClientError(Exception):
    def __init__(self, code, retryable=False, trace_id=""):
        super().__init__(code)
        self.code = code
        self.retryable = retryable
        self.trace_id = trace_id


@dataclass(frozen=True)
class AdAccountData:
    external_id: str
    name: str
    currency: str
    timezone_name: str
    account_status: str


@dataclass(frozen=True)
class CampaignData:
    external_id: str
    name: str
    objective: str
    effective_status: str
    provider_updated_at: datetime | None


@dataclass(frozen=True)
class DailyData:
    campaign_id: str
    date: date
    spend: Decimal
    impressions: int
    link_clicks: int | None


@dataclass(frozen=True)
class PageData:
    external_id: str
    name: str
    tasks: list[str]


def normalize_external_id(value):
    normalized = str(value).removeprefix("act_")
    if not ID_PATTERN.fullmatch(normalized):
        raise MetaClientError("INVALID_EXTERNAL_ID")
    return normalized


class MetaClient:
    host = "https://graph.facebook.com"

    def __init__(self, access_token=""):
        self.access_token = access_token
        self.version = settings.META_GRAPH_API_VERSION

    def authorization_url(self, state, intent="connect"):
        config_id = (
            settings.META_PUBLISH_LOGIN_CONFIG_ID
            if intent == "upgrade_publish"
            else settings.META_READ_LOGIN_CONFIG_ID
        )
        query = urlencode(
            {
                "client_id": settings.META_APP_ID,
                "config_id": config_id,
                "redirect_uri": f"{settings.PUBLIC_SITE_URL}/api/integrations/meta/callback/",
                "response_type": "code",
                "state": state,
            }
        )
        return f"https://www.facebook.com/{self.version}/dialog/oauth?{query}"

    def _request(self, path, params=None, token=None, timeout=30):
        if not self.version or not re.fullmatch(r"v[0-9]+\.[0-9]+", self.version):
            raise MetaClientError("META_API_VERSION_INVALID")
        query = urlencode(params or {})
        url = f"{self.host}/{self.version}/{path.lstrip('/')}"
        if query:
            url += f"?{query}"
        request = Request(url, headers={"Authorization": f"Bearer {token or self.access_token}"})
        try:
            with urlopen(request, timeout=timeout) as response:
                payload = json.loads(response.read().decode())
        except HTTPError as exc:
            try:
                payload = json.loads(exc.read().decode())
            except (ValueError, UnicodeDecodeError):
                payload = {}
            error = payload.get("error", {})
            provider_code = error.get("code")
            if exc.code == 429 or provider_code in {4, 17, 32, 613}:
                raise MetaClientError("META_RATE_LIMITED", retryable=True) from exc
            if provider_code in {102, 190, 200}:
                raise MetaClientError("META_ACCESS_LOST") from exc
            raise MetaClientError(
                "META_TEMPORARILY_UNAVAILABLE", retryable=exc.code >= 500
            ) from exc
        except (URLError, TimeoutError, json.JSONDecodeError) as exc:
            raise MetaClientError("META_TEMPORARILY_UNAVAILABLE", retryable=True) from exc
        if "error" in payload:
            raise MetaClientError("META_PROVIDER_ERROR")
        return payload

    def exchange_code(self, code):
        payload = self._request(
            "oauth/access_token",
            {
                "client_id": settings.META_APP_ID,
                "client_secret": settings.META_APP_SECRET,
                "redirect_uri": f"{settings.PUBLIC_SITE_URL}/api/integrations/meta/callback/",
                "code": code,
            },
            token=f"{settings.META_APP_ID}|{settings.META_APP_SECRET}",
            timeout=5,
        )
        return payload["access_token"]

    def validate_token(self, token, required_scopes=None):
        payload = self._request(
            "debug_token",
            {"input_token": token},
            token=f"{settings.META_APP_ID}|{settings.META_APP_SECRET}",
            timeout=5,
        ).get("data", {})
        scopes = payload.get("scopes", [])
        if not payload.get("is_valid") or str(payload.get("app_id")) != settings.META_APP_ID:
            raise MetaClientError("META_TOKEN_INVALID")
        required_scopes = set(required_scopes or {"ads_read"})
        if not required_scopes <= set(scopes):
            raise MetaClientError("META_PERMISSION_MISSING")
        return {
            "subject": normalize_external_id(payload.get("user_id", "")),
            "scopes": scopes,
            "expires_at": self._timestamp(payload.get("expires_at")),
            "data_access_expires_at": self._timestamp(payload.get("data_access_expires_at")),
        }

    @staticmethod
    def _timestamp(value):
        return datetime.fromtimestamp(value, tz=timezone.utc) if value else None

    def list_ad_accounts(self, after=""):
        params = {
            "fields": "id,name,currency,timezone_name,account_status",
            "limit": 20,
        }
        if after:
            params["after"] = after
        payload = self._request("me/adaccounts", params)
        results = [self._parse_ad_account(item) for item in payload.get("data", [])]
        return results, payload.get("paging", {}).get("cursors", {}).get("after")

    def list_pages(self, after=""):
        params = {"fields": "id,name,tasks", "limit": 100}
        if after:
            params["after"] = after
        payload = self._request("me/accounts", params)
        results = [
            PageData(
                external_id=normalize_external_id(item["id"]),
                name=str(item.get("name", ""))[:255],
                tasks=[str(task)[:64] for task in item.get("tasks", []) if isinstance(task, str)],
            )
            for item in payload.get("data", [])
        ]
        return results, payload.get("paging", {}).get("cursors", {}).get("after")

    def get_ad_account(self, external_id):
        normalized = normalize_external_id(external_id)
        return self._parse_ad_account(
            self._request(
                f"act_{normalized}",
                {"fields": "id,name,currency,timezone_name,account_status"},
            )
        )

    @staticmethod
    def _parse_ad_account(item):
        return AdAccountData(
            external_id=normalize_external_id(item["id"]),
            name=str(item.get("name", ""))[:255],
            currency=str(item.get("currency", ""))[:8],
            timezone_name=str(item.get("timezone_name", ""))[:64],
            account_status=str(item.get("account_status", ""))[:32],
        )

    def list_campaigns(self, external_account_id, after=""):
        account_id = normalize_external_id(external_account_id)
        params = {
            "fields": "id,name,objective,effective_status,updated_time",
            "limit": 100,
        }
        if after:
            params["after"] = after
        payload = self._request(f"act_{account_id}/campaigns", params)
        results = []
        for item in payload.get("data", []):
            updated = item.get("updated_time")
            results.append(
                CampaignData(
                    external_id=normalize_external_id(item["id"]),
                    name=str(item.get("name", ""))[:255],
                    objective=str(item.get("objective", ""))[:64],
                    effective_status=str(item.get("effective_status", ""))[:32],
                    provider_updated_at=(
                        datetime.fromisoformat(updated.replace("Z", "+00:00")) if updated else None
                    ),
                )
            )
        return results, payload.get("paging", {}).get("cursors", {}).get("after")

    def daily_insights(self, external_account_id, external_campaign_id, since, until, after=""):
        account_id = normalize_external_id(external_account_id)
        campaign_id = normalize_external_id(external_campaign_id)
        params = {
            "level": "campaign",
            "fields": "account_id,campaign_id,date_start,date_stop,spend,impressions,inline_link_clicks",
            "time_range": json.dumps({"since": since.isoformat(), "until": until.isoformat()}),
            "time_increment": 1,
            "filtering": json.dumps(
                [{"field": "campaign.id", "operator": "IN", "value": [campaign_id]}]
            ),
            "limit": 100,
        }
        if after:
            params["after"] = after
        payload = self._request(f"act_{account_id}/insights", params)
        rows = [self._parse_daily(row, account_id, campaign_id, since, until) for row in payload.get("data", [])]
        return rows, payload.get("paging", {}).get("cursors", {}).get("after")

    @staticmethod
    def _parse_daily(item, account_id, campaign_id, since, until):
        if normalize_external_id(item.get("account_id", "")) != account_id:
            raise MetaClientError("META_ACCOUNT_MISMATCH")
        if normalize_external_id(item.get("campaign_id", "")) != campaign_id:
            raise MetaClientError("META_CAMPAIGN_MISMATCH")
        if item.get("date_start") != item.get("date_stop"):
            raise MetaClientError("META_DATE_MISMATCH")
        row_date = date.fromisoformat(item["date_start"])
        if not since <= row_date <= until:
            raise MetaClientError("META_DATE_OUT_OF_RANGE")
        try:
            spend = Decimal(str(item["spend"]))
            impressions = int(item["impressions"])
            clicks = int(item["inline_link_clicks"]) if "inline_link_clicks" in item else None
        except (KeyError, ValueError, TypeError, InvalidOperation) as exc:
            raise MetaClientError("META_INVALID_METRIC") from exc
        if spend < 0 or impressions < 0 or (clicks is not None and clicks < 0):
            raise MetaClientError("META_INVALID_METRIC")
        return DailyData(campaign_id, row_date, spend, impressions, clicks)
