"""공식 원문 대조와 실제 로고 확보. LLM URL 응답을 완료로 취급하지 않는다."""

from automation.automatic_contract import brand_identity_matches, canonical, official_host_matches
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
        final, html = self.http.html(proposal["source_url"])
        if not official_host_matches(final, proposal["website"]):
            raise LLMError("company_domain_mismatch")
        fields, _, pages, urls, text = parse_page(final, html)
        documents = [{"url": final, "text": text, "checked_at": stamp()}]
        if proposal["website"] != final:
            home, home_html = self.http.html(proposal["website"])
            if not official_host_matches(home, proposal["website"]):
                raise LLMError("company_domain_mismatch")
            _, _, home_pages, home_urls, home_text = parse_page(home, home_html)
            pages.extend(home_pages)
            urls.extend(home_urls)
            documents.append({"url": home, "text": home_text, "checked_at": stamp()})
        # 직접 가져온 공식 원문에서 다시 추출한다. 검색 응답의 해설은 발췌로 저장하지 않는다.
        if not brand_identity_matches(brand, proposal) or any(
            canonical(proposal[key]) not in canonical(text)
            for key in ("brand_excerpt", "legal_excerpt")
        ):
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
                        "checked_at": stamp(),
                        "proof_text": text[:40000],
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
