"""공식 원문 대조와 실제 로고 확보. LLM URL 응답을 완료로 취급하지 않는다."""

from urllib.parse import urlsplit

from bs4 import BeautifulSoup

from automation.automatic_contract import canonical
from automation.collector.automatic_llm import LLMError
from automation.collector.company_research import parse_page, raster_logo
from automation.collector.research_http import FetchError, PublicHTTP
from automation.collector.research_store import stamp


class AutomaticCompanyResearch:
    def __init__(self, llm, http=None, browser=True):
        self.llm, self.http, self.browser = llm, http or PublicHTTP(), browser

    def investigate(self, brand):
        import time

        self.http.deadline = time.monotonic() + 120
        proposal = self.llm.discover(brand)
        if not all(
            proposal.get(key)
            for key in ("legal_name", "website", "source_url", "brand_excerpt", "legal_excerpt")
        ):
            raise LLMError("company_unidentified")
        origin = urlsplit(proposal["website"]).hostname
        final, html = self.http.html(proposal["source_url"])
        if canonical(urlsplit(final).hostname or "").removeprefix("www.") != canonical(
            origin or ""
        ).removeprefix("www."):
            raise LLMError("company_domain_mismatch")
        fields, _, pages, urls, text = parse_page(final, html)
        # 검색 요약을 사실 원문으로 저장하지 않는다. 직접 조회한 페이지와 재대조한다.
        normalized = canonical(text)
        for key in ("brand_excerpt", "legal_excerpt"):
            if canonical(proposal[key]) not in normalized:
                raise LLMError("company_proof_mismatch")
        if canonical(brand) not in canonical(proposal["brand_excerpt"]) or canonical(
            proposal["legal_name"]
        ) not in canonical(proposal["legal_excerpt"]):
            raise LLMError("company_identity_mismatch")
        documents = [{"url": final, "text": text, "checked_at": stamp()}]
        if proposal["website"] != final:
            home, home_html = self.http.html(proposal["website"])
            if (urlsplit(home).hostname or "").removeprefix("www.") != (origin or "").removeprefix(
                "www."
            ):
                raise LLMError("company_domain_mismatch")
            _, _, home_pages, home_urls, home_text = parse_page(home, home_html)
            pages.extend(home_pages)
            urls.extend(home_urls)
            documents.append({"url": home, "text": home_text, "checked_at": stamp()})
        # 명시적인 사용 조건도 사실과 같은 방식으로 원문에서 추출한다.
        rights = self._rights(documents, pages, origin)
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
                if self.llm.logo(brand, blob):
                    return {
                        **proposal,
                        "brand": brand,
                        "checked_at": stamp(),
                        "proof_text": text[:40000],
                        "products": fields.get("products", [])[:20],
                        "logo": {
                            "url": url,
                            "source_url": proposal["website"],
                            "method": method,
                            "rights": rights,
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

    def _rights(self, documents, pages, origin):
        from automation.collector.automatic_llm import PROOF, object_schema

        # 브랜드 자료/미디어킷/사용 조건 페이지도 제한된 범위에서 확인한다.
        for url in list(dict.fromkeys(pages))[:4]:
            if (urlsplit(url).hostname or "").removeprefix("www.") != (origin or "").removeprefix(
                "www."
            ):
                continue
            try:
                final, html = self.http.html(url)
                text = BeautifulSoup(html, "html.parser").get_text(" ", strip=True)
                documents.append({"url": final, "text": text[:16000], "checked_at": stamp()})
            except FetchError:
                continue
        value, _ = self.llm.ask(
            "공식 원문에 로고를 외부 사실형 기업 목록에서 사용할 수 있다는 명시적 사용 허락이 있을 때만 URL과 정확한 문장을 추출한다. "
            "미디어킷 존재·이미지 공개·저작권 표기만으로 허락을 만들지 않는다. 용도 제한이나 금지가 있으면 빈 값으로 반환한다.",
            {"documents": [{"url": d["url"], "text": d["text"][:12000]} for d in documents[:5]]},
            object_schema({"permission": PROOF}),
        )
        proof = value.get("permission", {})
        if proof.get("excerpt") and any(
            d["url"] == proof.get("url") and proof["excerpt"] in d["text"] for d in documents
        ):
            document = next(d for d in documents if d["url"] == proof["url"])
            return {
                **proof,
                "verified_text": document["text"][:40000],
                "checked_at": stamp(),
                "scope": "FACTUAL_DIRECTORY_IDENTIFICATION",
            }
        return {}
