import base64
import json
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from django.conf import settings

from .client import normalize_external_id


class MetaPublishError(Exception):
    def __init__(self, code, *, uncertain=False, trace_id=""):
        super().__init__(code)
        self.code = code
        self.uncertain = uncertain
        self.trace_id = trace_id


class MetaPublishClient:
    host = "https://graph.facebook.com"

    def __init__(self, access_token):
        self.access_token = access_token
        self.version = settings.META_GRAPH_API_VERSION

    def request(self, path, *, method="GET", data=None, fields="", timeout=60):
        if method == "GET":
            query = urlencode({"fields": fields}) if fields else ""
            url = f"{self.host}/{self.version}/{path.lstrip('/')}"
            if query:
                url += "?" + query
            body = None
        else:
            url = f"{self.host}/{self.version}/{path.lstrip('/')}"
            body = urlencode(data or {}).encode()
        request = Request(
            url,
            data=body,
            method=method,
            headers={
                "Authorization": f"Bearer {self.access_token}",
                "Content-Type": "application/x-www-form-urlencoded",
            },
        )
        try:
            with urlopen(request, timeout=timeout) as response:
                payload = json.loads(response.read().decode())
        except HTTPError as exc:
            try:
                payload = json.loads(exc.read().decode())
            except (ValueError, UnicodeDecodeError):
                payload = {}
            error = payload.get("error", {})
            trace_id = str(error.get("fbtrace_id", ""))[:128]
            if exc.code >= 500 or exc.code == 429:
                raise MetaPublishError("META_PUBLISH_UNKNOWN", uncertain=True, trace_id=trace_id) from exc
            raise MetaPublishError("META_PUBLISH_REJECTED", trace_id=trace_id) from exc
        except (URLError, TimeoutError, json.JSONDecodeError) as exc:
            raise MetaPublishError("META_PUBLISH_UNKNOWN", uncertain=method == "POST") from exc
        if "error" in payload:
            raise MetaPublishError("META_PUBLISH_REJECTED")
        return payload

    @staticmethod
    def object_id(payload):
        return normalize_external_id(payload.get("id", ""))

    def upload_image(self, account_id, image_bytes):
        payload = self.request(
            f"act_{normalize_external_id(account_id)}/adimages",
            method="POST",
            data={"bytes": base64.b64encode(image_bytes).decode()},
        )
        images = payload.get("images", {})
        first = next(iter(images.values()), {})
        image_hash = str(first.get("hash", ""))
        if not image_hash or len(image_hash) > 128:
            raise MetaPublishError("META_PUBLISH_REJECTED")
        return image_hash

    def create_campaign(self, account_id, *, name):
        return self.object_id(
            self.request(
                f"act_{normalize_external_id(account_id)}/campaigns",
                method="POST",
                data={
                    "name": name,
                    "objective": "OUTCOME_TRAFFIC",
                    "status": "PAUSED",
                    "special_ad_categories": "[]",
                },
            )
        )

    def create_adset(self, account_id, *, campaign_id, config):
        data = {
            "name": config["adset_name"],
            "campaign_id": normalize_external_id(campaign_id),
            "daily_budget": str(config["daily_budget_krw"]),
            "start_time": config["start_time"],
            "billing_event": "IMPRESSIONS",
            "optimization_goal": "LINK_CLICKS",
            "bid_strategy": "LOWEST_COST_WITHOUT_CAP",
            "targeting": json.dumps(
                {
                    "geo_locations": {"countries": ["KR"]},
                    "age_min": 18,
                    "age_max": 65,
                    "publisher_platforms": ["facebook"],
                    "facebook_positions": ["feed"],
                },
                separators=(",", ":"),
            ),
            "status": "PAUSED",
        }
        if config.get("end_time"):
            data["end_time"] = config["end_time"]
        return self.object_id(
            self.request(f"act_{normalize_external_id(account_id)}/adsets", method="POST", data=data)
        )

    def create_creative(self, account_id, *, image_hash, destination_url, page_id, payload, name):
        link_data = {
            "link": destination_url,
            "message": payload["copy"]["primary_text"],
            "name": payload["copy"]["headline"],
            "description": payload["copy"]["description"],
            "image_hash": image_hash,
            "call_to_action": {"type": payload["copy"]["cta"], "value": {"link": destination_url}},
        }
        story = {"page_id": normalize_external_id(page_id), "link_data": link_data}
        return self.object_id(
            self.request(
                f"act_{normalize_external_id(account_id)}/adcreatives",
                method="POST",
                data={"name": name, "object_story_spec": json.dumps(story, separators=(",", ":"))},
            )
        )

    def create_ad(self, account_id, *, adset_id, creative_id, name):
        return self.object_id(
            self.request(
                f"act_{normalize_external_id(account_id)}/ads",
                method="POST",
                data={
                    "name": name,
                    "adset_id": normalize_external_id(adset_id),
                    "creative": json.dumps({"creative_id": normalize_external_id(creative_id)}),
                    "status": "PAUSED",
                },
            )
        )

    def verify_paused(self, object_id):
        payload = self.request(normalize_external_id(object_id), fields="id,status,effective_status")
        if normalize_external_id(payload.get("id", "")) != normalize_external_id(object_id):
            raise MetaPublishError("META_OBJECT_MISMATCH")
        if payload.get("status") != "PAUSED":
            raise MetaPublishError("META_STATUS_MISMATCH")
        return payload
