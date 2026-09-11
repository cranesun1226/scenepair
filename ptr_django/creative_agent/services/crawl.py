from urllib.parse import urljoin, urlsplit

import tldextract
from bs4 import BeautifulSoup

from .url_safety import FetchResult, fetch_public_url, sanitized_url

_extract = tldextract.TLDExtract(suffix_list_urls=())


def registrable_domain(url):
    host = urlsplit(url).hostname or ""
    result = _extract(host)
    return ".".join(part for part in (result.domain, result.suffix) if part)


def extract_page(result: FetchResult):
    soup = BeautifulSoup(result.body, "html.parser")
    for node in soup(["script", "style", "noscript", "template", "svg"]):
        node.decompose()
    title = (soup.title.string if soup.title and soup.title.string else "").strip()[:255]
    text = " ".join(soup.get_text(" ", strip=True).split())[:60000]
    origin_domain = registrable_domain(result.final_url)
    links = []
    for anchor in soup.find_all("a", href=True):
        url = sanitized_url(urljoin(result.final_url, anchor["href"]))
        if registrable_domain(url) == origin_domain and url not in links:
            links.append(url)
        if len(links) == 20:
            break
    images = []
    for node in soup.find_all("img", src=True):
        url = sanitized_url(urljoin(result.final_url, node["src"]))
        if registrable_domain(url) == origin_domain and url not in images:
            images.append(url)
        if len(images) == 8:
            break
    return {
        "title": title,
        "excerpt": text[:20000],
        "model_text": text,
        "links": links,
        "images": images,
        "final_url": result.final_url,
    }


def collect_page(url, *, strict_seed=False):
    return extract_page(
        fetch_public_url(
            url,
            redirects=5 if strict_seed else 3,
            timeout=15 if strict_seed else 10,
            https_only=strict_seed,
        )
    )
