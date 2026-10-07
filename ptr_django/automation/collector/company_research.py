"""명시적 공식 문서의 값만 제안한다. 검색 순위는 기업 확정 근거가 아니다."""

from __future__ import annotations

import io
import json
import re
import time
from urllib.parse import urljoin, urlsplit

import httpx
from bs4 import BeautifulSoup
from PIL import Image, ImageOps

from automation.collector.research_http import FetchError, PublicHTTP, public_target
from automation.collector.research_store import stamp


def objects(value):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from objects(child)
    elif isinstance(value, list):
        for child in value:
            yield from objects(child)


def source(url, field, value, excerpt=None):
    return {
        "url": url,
        "field": field,
        "value": value,
        "excerpt": (excerpt or str(value))[:1000],
        "checked_at": stamp(),
    }


def parse_page(url, html):
    soup = BeautifulSoup(html, "html.parser")
    data, sources, pages, logo_urls = {}, [], [], []
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            nodes = list(objects(json.loads(script.string or script.get_text())))
        except (ValueError, RecursionError):
            continue
        for node in nodes:
            types = node.get("@type", [])
            types = [types] if isinstance(types, str) else types
            if not isinstance(types, list) or any(not isinstance(value, str) for value in types):
                continue
            if set(types) & {"Organization", "Corporation", "LocalBusiness"}:
                for field, key in [("brand", "name"), ("legal_name", "legalName")]:
                    value = node.get(key)
                    if isinstance(value, str):
                        data.setdefault(field, value[:120])
                        sources.append(source(url, field, value))
                logo = node.get("logo")
                if isinstance(logo, dict):
                    logo = logo.get("contentUrl") or logo.get("url")
                if isinstance(logo, str):
                    logo_urls.append(urljoin(url, logo))
            if "Product" in types and isinstance(node.get("name"), str):
                data.setdefault("products", []).append(node["name"][:200])
                sources.append(source(url, "products", node["name"]))
    for script in soup(["script", "style", "noscript"]):
        script.decompose()
    text = soup.get_text(" ", strip=True)
    legal = re.search(
        r"(?:상호(?:명)?|법인명|회사명)\s*[.:：]?\s*([^|\n]{2,100}?)(?=\s*(?:대표|사업자|주소|전화|고객|통신|이메일|$))",
        text,
    )
    if not legal:
        # 상호 라벨 없이 법인과 대표자 표기를 함께 쓰는 공식몰의 사업자 고지.
        legal = re.search(
            r"((?:주식회사\s+|\(주\)\s*|㈜\s*)[^|\n]{1,80}?)\s*\|\s*대표(?:자명|자|이사)?\s*[:：]",
            text,
        )
    if legal:
        value = legal.group(1).strip()
        data.setdefault("legal_name", value[:120])
        sources.append(source(url, "legal_name", value, legal.group(0)))
    for anchor in soup.find_all("a", href=True):
        label = anchor.get_text(" ", strip=True)
        href = anchor["href"]
        if href.startswith("#") or not href.strip():
            continue
        if href.startswith("mailto:"):
            # 한 footer 안의 고객센터 주소를 뒤쪽 제휴 문구와 연결하지 않는다.
            preceding = []
            for sibling in anchor.previous_siblings:
                if getattr(sibling, "name", None) == "a" or (
                    hasattr(sibling, "find")
                    and not isinstance(sibling, str)
                    and sibling.find("a", href=re.compile(r"^mailto:"))
                ):
                    break
                piece = (
                    sibling.get_text(" ", strip=True)
                    if hasattr(sibling, "get_text")
                    else str(sibling).strip()
                )
                preceding.insert(0, piece)
                if len(" ".join(preceding)) >= 160:
                    break
            context = " ".join(preceding + [label]).strip()
            if (
                not preceding
                and len(anchor.parent.find_all("a", href=re.compile(r"^mailto:"))) == 1
            ):
                context = anchor.parent.get_text(" ", strip=True)[:200]
            if re.search(r"제휴|협업|마케팅|광고|파트너", context):
                value = href[7:].split("?")[0]
                if re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", value):
                    data.setdefault("contacts", []).append(
                        {"kind": "BUSINESS_EMAIL", "value": value}
                    )
                    sources.append(source(url, "contacts", value, context))
        elif re.search(r"문의|Contact|제휴|협업", label, re.I):
            target = urljoin(url, href)
            if urlsplit(target).scheme in {"http", "https"}:
                data.setdefault("contacts", []).append(
                    {
                        "kind": "FORM"
                        if re.search(r"제휴|협업|마케팅", label)
                        else "GENERAL_CONTACT",
                        "value": target,
                    }
                )
                sources.append(source(url, "contacts", target, label))
        if re.search(
            r"회사|소개|About|제품|Product|문의|Contact|브랜드|미디어|보도|캠페인|사업자|이용약관|개인정보|Terms|Privacy",
            label,
            re.I,
        ):
            target = urljoin(url, href)
            if re.search(r"회사|소개|사업자|이용약관|개인정보|About|Terms|Privacy", label, re.I):
                pages.insert(0, target)
            else:
                pages.append(target)
        # 공식몰이 제품명을 링크 본문에 직접 표시한 경우만 사용한다.
        product_path = urlsplit(href).path
        if label and (
            product_path.endswith("/product/detail.html")
            or re.search(r"/product/[^/]+/\d+(?:/|$)", product_path)
        ):
            product_url = urljoin(url, href)
            if urlsplit(product_url).hostname == urlsplit(url).hostname:
                data.setdefault("products", []).append(label[:200])
                sources.append(source(product_url, "products", label[:200]))
    for img in soup.find_all("img"):
        ancestor = img.find_parent(attrs={"class": re.compile(r"logo", re.I)})
        hints = " ".join(str(img.get(k, "")) for k in ("alt", "class", "id", "src", "data-src"))
        if ancestor or re.search(r"logo|로고", hints, re.I):
            for attr in ("data-src", "data-original", "src"):
                value = img.get(attr)
                if isinstance(value, str) and value and not value.startswith("data:"):
                    logo_urls.append(urljoin(url, value))
    for anchor in soup.find_all("a", href=True):
        if re.search(r"youtube\.com/watch|youtu\.be/", anchor["href"]):
            text += "\n" + anchor.parent.get_text(" ", strip=True) + " " + anchor["href"]
    return data, sources, pages, logo_urls, text


def raster_logo(body):
    import warnings

    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        with Image.open(io.BytesIO(body)) as original:
            if (
                original.format not in {"PNG", "JPEG", "WEBP"}
                or getattr(original, "is_animated", False)
                or max(original.size) > 4096
            ):
                raise ValueError
            original.load()
            picture = ImageOps.exif_transpose(original).convert("RGBA")
            picture.thumbnail((256, 256))
            clean = Image.new("RGBA", picture.size)
            clean.paste(picture)
            output = io.BytesIO()
            clean.save(output, "WEBP", lossless=True)
            return output.getvalue()


class CompanyResearch:
    def __init__(
        self,
        client_id="",
        client_secret="",
        browser=False,
        http=None,
        provider="developers",
        search_approved=False,
        before_api=None,
        deadline=None,
    ):
        if provider not in {"developers", "api_hub"}:
            raise ValueError("NAVER_SEARCH_PROVIDER는 developers 또는 api_hub로 지정해 주세요.")
        self.client_id, self.client_secret = client_id, client_secret
        self.provider, self.search_approved = provider, search_approved
        self.browser, self.http = browser, http or PublicHTTP()
        self.before_api, self.deadline = before_api, deadline
        self.search_calls = 0
        self.errors = []
        self.search_disabled_reason = ""

    def pause(self, delay):
        if self.http.deadline and time.monotonic() + delay >= self.http.deadline:
            raise FetchError("company_time_limit")
        time.sleep(delay)

    def search(self, brand):
        if self.search_disabled_reason:
            self.errors.append(self.search_disabled_reason)
            return []
        if not self.client_id or not self.client_secret:
            self.errors.append("naver_not_configured")
            return []
        if not self.search_approved:
            self.errors.append("naver_policy_review_required")
            return []
        if self.provider == "api_hub":
            endpoint = "https://naverapihub.apigw.ntruss.com/search/v1/webkr"
            headers = {
                "X-NCP-APIGW-API-KEY-ID": self.client_id,
                "X-NCP-APIGW-API-KEY": self.client_secret,
            }
        else:
            endpoint = "https://openapi.naver.com/v1/search/webkr.json"
            headers = {
                "X-Naver-Client-Id": self.client_id,
                "X-Naver-Client-Secret": self.client_secret,
            }
        urls = []
        for suffix in ["공식", "회사", "제휴 문의"]:
            if self.search_calls >= 1000:
                self.errors.append("naver_budget_exhausted")
                break
            try:
                with httpx.Client(timeout=15, trust_env=False) as client:
                    for attempt in range(3):
                        if self.search_calls >= 1000:
                            self.errors.append("naver_budget_exhausted")
                            return list(dict.fromkeys(urls))
                        if self.before_api:
                            self.before_api()
                        self.search_calls += 1
                        try:
                            response = client.get(
                                endpoint,
                                timeout=self.http.remaining(),
                                params={"query": brand + " " + suffix, "display": 10},
                                headers=headers,
                            )
                        except httpx.HTTPError:
                            if attempt == 2:
                                raise
                            self.pause(2**attempt)
                            continue
                        if (
                            response.status_code != 429
                            and response.status_code < 500
                            or attempt == 2
                        ):
                            break
                        try:
                            delay = min(
                                30,
                                max(
                                    0,
                                    float(response.headers.get("Retry-After", 2**attempt)),
                                ),
                            )
                        except ValueError:
                            delay = 2**attempt
                        self.pause(delay)
                    if response.status_code in {401, 403, 429}:
                        self.search_disabled_reason = (
                            "naver_auth_failed"
                            if response.status_code in {401, 403}
                            else "naver_throttled"
                        )
                        self.errors.append(self.search_disabled_reason)
                        break
                    response.raise_for_status()
                    payload = response.json()
                    items = payload.get("items") if isinstance(payload, dict) else None
                    if not isinstance(items, list) or any(
                        not isinstance(item, dict) for item in items
                    ):
                        raise ValueError("invalid_search_response")
                    urls.extend(item["link"] for item in items if isinstance(item.get("link"), str))
            except (httpx.HTTPError, ValueError, KeyError):
                self.errors.append("naver_search_failed")
                break
            except FetchError as exc:
                self.errors.append(str(exc))
                break
        return list(dict.fromkeys(urls))

    def investigate(self, suggestion, website=""):
        result = json.loads(json.dumps(suggestion))
        self.errors = []
        self.http.deadline = min(time.monotonic() + 120, self.deadline or float("inf"))
        if not result.get("brand"):
            return result, None
        candidates = [website] if website else self.search(result["brand"])
        verified = []
        safe_candidates = []
        fetched_pages = 0
        logo_sources = {}
        page_texts = []
        for url in candidates[:10]:
            try:
                fetched_pages += 1
                final, html = self.http.html(url)
                safe_candidates.append(url)
                fields, sources, pages, logos, text = parse_page(final, html)
                if self.browser and len(text) < 200:
                    try:
                        final, rendered = self.http.rendered(final)
                        fields, sources, pages, logos, text = parse_page(final, rendered)
                    except FetchError:
                        result["browser_review_required"] = True
                if website or (
                    fields.get("brand", "").casefold().replace(" ", "")
                    == result["brand"].casefold().replace(" ", "")
                ):
                    verified.append((final, fields, sources, pages, logos, text))
            except (FetchError, ValueError) as exc:
                self.errors.append(
                    str(exc) if isinstance(exc, FetchError) else "invalid_company_page"
                )
                continue
        domains = {urlsplit(item[0]).hostname.removeprefix("www.") for item in verified}
        if len(domains) != 1:
            result["status"] = "NEEDS_COMPANY"
            result["website_candidates"] = safe_candidates
            result["failures"] = sorted(set(self.errors))
            return result, None
        final, fields, sources, pages, logos, text = verified[0]
        fields["website"] = final
        sources.append(source(final, "website", final))
        logo_sources.update({url: final for url in logos})
        page_texts.append((final, text))
        seen = {final}
        for page_url in pages:
            if fetched_pages >= 10:
                break
            if urlsplit(page_url).hostname != urlsplit(final).hostname or page_url in seen:
                continue
            seen.add(page_url)
            fetched_pages += 1
            try:
                page_final, page_html = self.http.html(page_url)
                if urlsplit(page_final).hostname != urlsplit(final).hostname:
                    continue
                more, proof, _, more_logos, more_text = parse_page(page_final, page_html)
                for key, value in more.items():
                    if isinstance(value, list):
                        fields.setdefault(key, []).extend(value)
                    else:
                        fields.setdefault(key, value)
                sources.extend(proof)
                logos.extend(more_logos)
                logo_sources.update({url: page_final for url in more_logos})
                page_texts.append((page_final, more_text))
            except (FetchError, ValueError) as exc:
                self.errors.append(
                    str(exc) if isinstance(exc, FetchError) else "invalid_company_page"
                )
                continue
        # 공식 페이지가 영상 URL과 협찬 관계를 함께 명시한 경우만 캠페인 근거로 제안한다.
        for page_url, body in page_texts:
            if result["video_id"] in body:
                at = body.find(result["video_id"])
                excerpt = body[max(0, at - 150) : at + 200]
                if re.search(r"협찬|유료\s*광고|sponsored by|PPL", excerpt, re.I):
                    sources.append(source(page_url, "campaign", result["video_id"], excerpt))
        fields["products"] = list(dict.fromkeys(fields.get("products", [])))[:50]
        contacts = fields.get("contacts", [])
        fields["contacts"] = list({(row["kind"], row["value"]): row for row in contacts}.values())[
            :50
        ]
        result.update(
            company=fields,
            sources=sources[:200],
            status="NEW",
            failures=sorted(set(self.errors)),
        )
        blob = None
        for logo_url in list(dict.fromkeys(logos))[:3]:
            try:
                self.http.remaining()
                public_target(logo_url)
            except FetchError:
                continue
            result["logo"] = {
                "url": logo_url,
                "source_url": logo_sources.get(logo_url, final),
                "usage_confirmed": False,
                "usage_terms": "확인 필요",
            }
            if urlsplit(logo_url).path.lower().endswith(".svg"):
                continue
            try:
                if not self.http.allowed(logo_url):
                    continue
                _, response = self.http.fetch(logo_url)
                blob = raster_logo(response.content)
                result["logo"]["file"] = f"logos/{result['id']}.webp"
                break
            except (
                FetchError,
                ValueError,
                OSError,
                Image.DecompressionBombError,
                Image.DecompressionBombWarning,
            ):
                continue
        return result, blob
