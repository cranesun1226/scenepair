"""공식 원문 대조와 실제 로고 확보. LLM URL 응답을 완료로 취급하지 않는다."""

import re
from urllib.parse import urlsplit

from automation.automatic_contract import (
    brand_identity_matches,
    canonical,
    fingerprint,
    official_host_matches,
)
from automation.collector.automatic_llm import LLMError
from automation.collector.company_research import parse_page, raster_logo
from automation.collector.research_http import FetchError, PublicHTTP
from automation.collector.research_store import stamp


class AutomaticCompanyResearch:
    def __init__(self, llm, http=None, browser=True):
        self.llm, self.http, self.browser = llm, http or PublicHTTP(), browser

    def investigate(self, brand, context=None, verified_source=None):
        import time

        self.http.deadline = time.monotonic() + 240
        feedback = None
        failures = []
        if verified_source:
            try:
                # 저장한 출처도 현재 공식 원문과 이미지에 다시 대조한다.
                return self._investigate(brand, dict(verified_source))
            except (LLMError, FetchError) as exc:
                if str(exc) in {
                    "network_error",
                    "dns_timeout",
                    "company_time_limit",
                    "llm_request_failed",
                }:
                    raise
                failures.append(
                    {
                        "reason": str(exc),
                        "website": verified_source.get("website", ""),
                        "source_url": verified_source.get("source_url", ""),
                    }
                )
                feedback = {"failures": failures, "reason": str(exc)}
        for attempt in range(3):
            proposal = {}
            try:
                proposal = (
                    self.llm.discover(brand)
                    if feedback is None and not context
                    else self.llm.discover(brand, feedback=feedback, context=context)
                )
                previous = next(
                    (
                        failure
                        for failure in failures
                        if failure["source_url"]
                        and failure["source_url"] == proposal.get("source_url")
                        and failure["website"] == proposal.get("website")
                    ),
                    None,
                )
                if previous:
                    raise LLMError(previous["reason"])
                return self._investigate(brand, proposal)
            except (LLMError, FetchError) as exc:
                if (
                    str(exc)
                    not in {
                        "uncited_company",
                        "company_unidentified",
                        "company_proof_mismatch",
                        "company_identity_mismatch",
                        "company_domain_mismatch",
                        "robots_disallowed",
                        "http_403",
                        "http_404",
                        "logo_unavailable",
                    }
                    or attempt == 2
                ):
                    raise
                failures.append(
                    {
                        "reason": str(exc),
                        "website": proposal.get("website", ""),
                        "source_url": proposal.get("source_url", ""),
                        **getattr(exc, "feedback", {}),
                    }
                )
                feedback = {
                    "failures": failures,
                    "reason": str(exc),
                    "instruction": "이전 실패를 수정하고 한국어 공식 사이트의 상점명·회사 정보·운영 법인 원문을 찾는다. 이전 페이지에 근거가 없으면 같은 페이지를 반복하지 않는다.",
                }
        raise LLMError("company_unidentified")

    def _investigate(self, brand, proposal):
        if not proposal.get("website") or not proposal.get("source_url"):
            raise LLMError("company_unidentified")
        if not official_host_matches(proposal["source_url"], proposal["website"]):
            raise LLMError("company_domain_mismatch")
        original_website, original_source = proposal["website"], proposal["source_url"]
        try:
            final, html = self.http.html(original_source)
        except FetchError as exc:
            if original_source == original_website or str(exc) not in {
                "robots_disallowed",
                "http_403",
                "http_404",
            }:
                raise
            # 차단된 페이지를 우회하지 않는다. 독립적으로 허용된 공식 홈페이지를 조사한다.
            final, html = self.http.html(original_website)
            proposal["source_fallback_reason"] = str(exc)
            original_source = original_website
            for key in ("brand_excerpt", "legal_excerpt", "_proof_snapshot"):
                proposal.pop(key, None)
        fields, _, pages, urls, text = parse_page(final, html)

        def populated_page(url, body, content):
            if self.browser and len(content) < 120 and re.search(r"<script\b", body, re.I):
                rendered, rendered_html = self.http.rendered(url)
                if not official_host_matches(rendered, original_website):
                    raise LLMError("company_domain_mismatch")
                return rendered, rendered_html
            return url, body

        populated, populated_html = populated_page(final, html, text)
        if populated_html != html or populated != final:
            final, html = populated, populated_html
            fields, _, pages, urls, text = parse_page(final, html)
        documents = [{"url": final, "text": text, "checked_at": stamp()}]
        if original_website != original_source:
            home, home_html = self.http.html(original_website)
            _, _, home_pages, home_urls, home_text = parse_page(home, home_html)
            populated, populated_html = populated_page(home, home_html, home_text)
            if populated != home or populated_html != home_html:
                home, home_html = populated, populated_html
                _, _, home_pages, home_urls, home_text = parse_page(home, home_html)
            pages.extend(home_pages)
            urls.extend(home_urls)
            documents.append({"url": home, "text": home_text, "checked_at": stamp()})
        else:
            home = final
        # 인용 출처와 홈페이지가 함께 같은 최종 공식 호스트로 이동한 경우만 연결한다.
        if not official_host_matches(final, home):
            raise LLMError("company_domain_mismatch")
        proposal["website"] = home
        proposal["source_url"] = final
        if home != original_website or final != original_source:
            proposal["discovered_website"] = original_website
            proposal["discovered_source_url"] = original_source
        snapshot = proposal.pop("_proof_snapshot", {})
        if isinstance(snapshot, dict) and snapshot.get("digest") == fingerprint(text):
            for key in ("brand_excerpt", "legal_excerpt"):
                bounds = snapshot.get(key, [])
                if (
                    isinstance(bounds, (list, tuple))
                    and len(bounds) == 2
                    and all(type(i) is int for i in bounds)
                    and 0 <= bounds[0] < bounds[1] <= len(text)
                ):
                    proposal[key] = text[bounds[0] : bounds[1]]
        # 직접 가져온 공식 원문에서 다시 추출한다. 검색 응답의 해설은 발췌로 저장하지 않는다.
        if (
            not brand_identity_matches(brand, proposal)
            or canonical(proposal.get("legal_name", ""))
            not in canonical(proposal.get("legal_excerpt", ""))
            or any(
                not proposal.get(key) or canonical(proposal[key]) not in canonical(text)
                for key in ("brand_excerpt", "legal_excerpt")
            )
        ):

            def additional_documents():
                # 실제 공식 페이지가 링크한 회사·약관 원문만 추가 조사한다.
                initial_document_count = len(documents)
                ranked = sorted(
                    dict.fromkeys(pages),
                    key=lambda url: (
                        not bool(
                            re.search(
                                r"company|about|business|terms|privacy|회사|사업자|약관",
                                urlsplit(url).path,
                                re.I,
                            )
                        ),
                        urlsplit(url).path.count("/"),
                    ),
                )
                for page in ranked[:8]:
                    if len(documents) >= 4 or len(documents) - initial_document_count >= 2:
                        break
                    if page in {d["url"] for d in documents} or not official_host_matches(
                        page, home
                    ):
                        continue
                    try:
                        actual, body = self.http.html(page)
                        if not official_host_matches(actual, home):
                            continue
                        _, _, _, linked_logos, content = parse_page(actual, body)
                        if actual not in {d["url"] for d in documents}:
                            documents.append(
                                {"url": actual, "text": content, "checked_at": stamp()}
                            )
                            urls.extend(linked_logos)
                    except FetchError:
                        continue
                return len(documents) > initial_document_count

            try:
                checked = self.llm.verify_company(brand, documents)
            except LLMError as exc:
                if str(exc) != "company_proof_mismatch" or not additional_documents():
                    raise
                checked = self.llm.verify_company(brand, documents)
            if (
                not isinstance(checked, dict)
                or checked.get("source_url") not in {d["url"] for d in documents}
                or not all(
                    isinstance(checked.get(key), str) and checked[key]
                    for key in ("legal_name", "brand_excerpt", "legal_excerpt")
                )
            ):
                raise LLMError("company_proof_mismatch")
            if "official_brand" in checked:
                proposal["official_brand"] = checked["official_brand"]
            proposal.update(
                {
                    key: checked[key]
                    for key in ("legal_name", "source_url", "brand_excerpt", "legal_excerpt")
                }
            )
            text = next(d["text"] for d in documents if d["url"] == proposal["source_url"])
        normalized = canonical(text)
        if any(
            not proposal.get(key) or canonical(proposal[key]) not in normalized
            for key in ("brand_excerpt", "legal_excerpt")
        ):
            raise LLMError("company_proof_mismatch")
        if not brand_identity_matches(brand, proposal) or canonical(
            proposal["legal_name"]
        ) not in canonical(proposal["legal_excerpt"]):
            raise LLMError("company_identity_mismatch")
        snapshot = {"digest": fingerprint(text)}
        for key in ("brand_excerpt", "legal_excerpt"):
            start = text.find(proposal[key])
            if start < 0:
                snapshot = {}
                break
            snapshot[key] = [start, start + len(proposal[key])]
        candidates = []
        for url in list(dict.fromkeys(urls))[:5]:
            try:
                if not self.http.allowed(url):
                    continue
                actual, response = self.http.fetch(url, check_robots=True)
                blob = raster_logo(response.content)
                candidates.append((blob, actual, "download"))
            except (FetchError, ValueError, OSError):
                continue

        def accepted(items):
            for blob, url, method in items:
                if self.llm.logo(proposal.get("official_brand") or brand, blob):
                    return {
                        **proposal,
                        "brand": brand,
                        "_proof_snapshot": snapshot,
                        "checked_at": stamp(),
                        "proof_text": (
                            proposal["brand_excerpt"] + "\n" + proposal["legal_excerpt"]
                        ),
                        "products": fields.get("products", [])[:20],
                        "logo": {
                            "url": url,
                            "source_url": proposal["website"],
                            "method": method,
                        },
                    }, blob
            return None

        result = accepted(candidates)
        if result:
            return result
        if self.browser:
            try:
                rendered, _, images = self.http.rendered_assets(proposal["website"])
                result = accepted(
                    [(raster_logo(image), rendered, "element_capture") for image in images]
                )
                if result:
                    return result
            except (FetchError, ValueError, OSError):
                pass
        raise LLMError("logo_unavailable")
