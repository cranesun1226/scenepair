"""영상 원문에 근거한 광고주 계약. 법인·공식 사이트·소유권은 추정하지 않는다."""

import ipaddress
import re
import unicodedata
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from .automatic_contract import canonical, clean_keywords, fingerprint, relation_source

VERSION = 2
MODEL = "gpt-6-luna"
MAX_ADVERTISERS = 50
MAX_ALIASES = 20
KINDS = {"PROMOTION", "PAID", "AFFILIATE", "RETAILER", "SELF_PROMO", "UNKNOWN"}
PUBLIC_KINDS = {"PROMOTION", "PAID"}
ALIAS_KINDS = {"SERVICE_ALIAS", "BRAND_PRODUCT", "SAME_ENTITY"}
URL_PATTERN = re.compile(r"https?://[^\s<>\"'`]+", re.I)
PAID_DISCLOSURE = re.compile(
    r"유료\s*광고|유료\s*협찬|광고\s*포함|paid\s+(?:promotion|partnership)|#ad\b", re.I
)


def title_evidence(record):
    if record.get("title_source_version", 1) != 1:
        return False
    title = record.get("title", "")
    if not isinstance(title, str) or record.get("paid_promotion") is not True:
        return False
    if re.search(r"\bvs\b|비교|논란|뉴스", title, re.I):
        return False
    if re.search(r"광고.{0,12}(?:아니|없|미포함)|(?:not|no)\s+(?:a\s+)?paid", title, re.I):
        return False
    return bool(
        re.search(
            r"\[\s*유료\s*광고\s*\]|#유료광고\b|유료\s*광고(?:를)?\s*포함|"
            r"(?:^|\s)유료\s*광고\s*$|paid\s+partnership|#ad\b",
            title,
            re.I,
        )
    )


def youtube_source(record, field):
    if field == "title" and title_evidence(record):
        return record["title"]
    if field == "description":
        value = record.get("description", "")
        return value if isinstance(value, str) else None
    if isinstance(field, str) and re.fullmatch(r"creator_comment:\d+", field):
        return relation_source(record, field)
    return None


def safe_source_url(value, *, _depth=0):
    """공개 목적지 주소만 표시한다. 쿼리·fragment·인증 정보는 보관하지 않는다."""
    if not isinstance(value, str) or not value or len(value) > 2000:
        return None
    if "\\" in value or any(ord(char) < 32 for char in value):
        return None
    try:
        parsed = urlsplit(value.rstrip(".,;!?)]}"))
        host = (parsed.hostname or "").lower().rstrip(".")
        if (
            host in {"youtube.com", "www.youtube.com", "m.youtube.com"}
            and parsed.path == "/redirect"
            and _depth < 2
        ):
            target = dict(parse_qsl(parsed.query)).get("q")
            return safe_source_url(target, _depth=_depth + 1) if target else None
        if parsed.scheme.lower() not in {"http", "https"} or parsed.username or parsed.password:
            return None
        if (
            not host
            or "." not in host
            and ":" not in host
            or "%" in host
            or host == "localhost"
            or host.endswith((".localhost", ".local", ".internal"))
        ):
            return None
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            address = None
        if address and not address.is_global:
            return None
        if address is None and re.fullmatch(
            r"(?:[0-9]+|0x[0-9a-f]+)", host.rsplit(".", 1)[-1], re.I
        ):
            # 브라우저가 축약·8진·16진 IPv4로 해석하는 주소를 DNS 이름으로 통과시키지 않는다.
            return None
        host = host.encode("idna").decode("ascii")
        port = parsed.port
        if (
            port
            and port not in {80, 443}
            and not (parsed.scheme.lower() == "https" and port == 8443)
        ):
            return None
        if ":" in host:
            host = "[" + host + "]"
        if port and (parsed.scheme.lower(), port) not in {("http", 80), ("https", 443)}:
            host += ":" + str(port)
        public_query = []
        numeric = {
            "id",
            "no",
            "pid",
            "product",
            "product_id",
            "product_no",
            "item",
            "item_id",
            "goodsNo",
            "goods_no",
            "category_id",
            "cate_no",
        }
        for key, content in parse_qsl(parsed.query):
            if (
                key in numeric
                and re.fullmatch(r"[0-9]{1,20}", content)
                or key == "sku"
                and re.fullmatch(r"[A-Za-z0-9_-]{1,60}", content)
                or key == "v"
                and re.fullmatch(r"[A-Za-z0-9_-]{11}", content)
            ):
                public_query.append((key, content))
        return urlunsplit(
            (parsed.scheme.lower(), host, parsed.path or "/", urlencode(public_query), "")
        )
    except (ValueError, UnicodeError):
        return None


def extract_source_links(record):
    """설명과 검증된 제작자 댓글의 URL을 원문 순서대로 추린다. 외부 요청은 없다."""
    fields = ["description"]
    sources = record.get("supplemental_sources", [])
    if isinstance(sources, list):
        fields.extend(
            "creator_comment:" + str(index)
            for index, source in enumerate(sources)
            if isinstance(source, dict) and source.get("kind") == "creator_comment"
        )
    links = []
    for field in fields:
        text = youtube_source(record, field)
        if not text:
            continue
        for match in URL_PATTERN.finditer(text):
            url = safe_source_url(match.group())
            if url:
                links.append(
                    {
                        "url": url,
                        "source_field": field,
                        "excerpt": match.group(),
                        "source": "DESCRIPTION" if field == "description" else "CREATOR_COMMENT",
                    }
                )
    return links


def name_in_text(name, text):
    suffix = r"(?=(?:으로부터|로부터|에서는|입니다|이라고|이라는|이에요|예요|이다|에서|에게|으로|부터|까지|은|는|이|가|을|를|의|와|과|로|도|만)?(?:$|[^\w]))"
    normalized = canonical(text)
    if re.search(r"(?<!\w)" + re.escape(canonical(name)) + suffix, normalized):
        return True
    # 광고 고지 해시태그만 허용한다. 브랜드A를 브랜드AB에서 회수하지 않는다.
    return bool(
        re.search(
            r"(?<!\w)#" + re.escape(canonical(name)) + r"(?:유료광고|광고|협찬)(?=$|[^\w])",
            normalized,
        )
    )


def grounded_text(record, name, field, excerpt):
    source = youtube_source(record, field)
    if (
        not isinstance(name, str)
        or not 0 < len(name.strip()) <= 120
        or not isinstance(excerpt, str)
        or not 0 < len(excerpt) <= 1000
        or source is None
        or excerpt not in source
        or not name_in_text(name.strip(), excerpt)
    ):
        raise ValueError("ungrounded_advertiser")
    return excerpt


def alias_is_explicit(representative, alias, kind, excerpt):
    """명시한 소속·별칭만 묶는다. 접두사, 목록, 공유 링크는 동일성 근거가 아니다."""
    left, right, text = map(canonical, (representative, alias, excerpt))
    if not all(name_in_text(name, text) for name in (left, right)):
        return False
    # 소속 관계의 의미는 한 번의 모델 판정에 맡긴다. 서버는 허용한 관계 유형과
    # 두 이름이 들어 있는 실제 원문을 재확인한다. 표현 목록으로 정상 사례를 막지 않는다.
    return kind in ALIAS_KINDS


def product_in_source(record, product):
    if not isinstance(product, str):
        return False
    if not product:
        return True
    fields = ["description"]
    if title_evidence(record):
        fields.append("title")
    sources = record.get("supplemental_sources", [])
    if isinstance(sources, list):
        fields.extend("creator_comment:" + str(i) for i in range(len(sources)))
    text = "\n".join(youtube_source(record, field) or "" for field in fields)
    return canonical(product) in canonical(URL_PATTERN.sub("", text))


def validate_video_advertisers(record, items, *, diagnostics=None):
    """모델 판정의 이름·발췌·링크 연결을 서버와 수집기가 같은 규칙으로 검증한다."""
    if not isinstance(items, list) or len(items) > MAX_ADVERTISERS:
        raise ValueError("invalid_advertisers")
    links, clean = extract_source_links(record), []
    required = {
        "name",
        "product",
        "kind",
        "source_field",
        "excerpt",
        "link_indexes",
        "aliases",
        "keywords",
    }
    for item in items:
        if not isinstance(item, dict) or not required.issubset(item):
            raise ValueError("invalid_advertiser")
        name, kind = item["name"], item["kind"]
        if item["source_field"] == "title" and kind != "PAID":
            raise ValueError("unconfirmed_title_relationship")
        if kind not in KINDS or not isinstance(item["product"], str) or len(item["product"]) > 300:
            raise ValueError("invalid_advertiser")
        grounded_text(record, name, item["source_field"], item["excerpt"])
        name = " ".join(name.split())
        if not product_in_source(record, item["product"]):
            raise ValueError("ungrounded_product")
        indexes = item["link_indexes"]
        if (
            not isinstance(indexes, list)
            or len(indexes) > 50
            or any(type(i) is not int or not 0 <= i < len(links) for i in indexes)
        ):
            raise ValueError("invalid_advertiser_links")
        aliases = item["aliases"]
        if not isinstance(aliases, list) or len(aliases) > MAX_ALIASES:
            raise ValueError("invalid_advertiser_aliases")
        names, checked_aliases = [name], []
        for alias in aliases:
            if (
                not isinstance(alias, dict)
                or set(alias) != {"name", "kind", "source_field", "excerpt"}
                or alias["kind"] not in ALIAS_KINDS
            ):
                raise ValueError("invalid_advertiser_alias")
            grounded_text(record, alias["name"], alias["source_field"], alias["excerpt"])
            if not alias_is_explicit(name, alias["name"], alias["kind"], alias["excerpt"]):
                raise ValueError("ungrounded_advertiser_alias")
            alias_key = canonical(alias["name"])
            if alias_key in {canonical(value) for value in names}:
                raise ValueError("duplicate_advertiser_alias")
            names.append(alias["name"].strip())
            checked_aliases.append(alias)
        selected, linked = [], set()
        for index in dict.fromkeys(indexes):
            link = links[index]
            if link["url"] not in linked:
                selected.append({"url": link["url"], "source": link["source"]})
                linked.add(link["url"])
        clean.append(
            {
                **{key: item[key] for key in required},
                "name": name,
                "aliases": checked_aliases,
                "keywords": clean_keywords(item["keywords"], name),
                "links": selected,
                "promoted_names": names,
            }
        )
    normalized, reasons = normalize_advertisers(clean, links)
    if diagnostics is not None:
        diagnostics.extend(reasons)
    return normalized


def _coalesce_primary(items, source_links):
    """이미 개별 검증한 동일 명칭만 모은다. 서로 다른 역할의 링크는 옮기지 않는다."""
    groups = {}
    for item in items:
        groups.setdefault(canonical(item["name"]), []).append(item)
    clean, reasons, ambiguous = [], [], set()
    for name, group in groups.items():
        if len(group) == 1:
            clean.extend(group)
            continue
        public = [item for item in group if item["kind"] in PUBLIC_KINDS]
        kinds = {item["kind"] for item in group}
        conflict = bool(public and len(public) != len(group)) or (not public and len(kinds) > 1)
        if conflict:
            reasons.append("conflicting_duplicate_advertiser_role")
        hosts = [
            frozenset(
                urlsplit(link["url"]).hostname.lower().removeprefix("www.")
                for link in item["links"]
            )
            for item in public
        ]
        if any(
            first and second and first.isdisjoint(second) for first in hosts for second in hosts
        ):
            # 같은 900자 근거 구간이어도 동명 광고의 서로 다른 안내 범위를 합치지 않는다.
            ambiguous.add(name)
            reasons.append("ambiguous_same_name_scope")
            scoped = {}
            for item, scope in zip(public, hosts, strict=True):
                scoped.setdefault(tuple(sorted(scope)), []).append(item)
            for scope in sorted(scoped):
                rows, scoped_reasons, _ = _coalesce_primary(scoped[scope], source_links)
                clean.extend(rows)
                reasons.extend(scoped_reasons)
            continue
        selected = sorted(
            public or group,
            key=lambda item: (
                0 if item["kind"] == "PAID" else 1 if item["kind"] == "PROMOTION" else 2,
                item["source_field"] != "description",
                item["source_field"],
                item["name"],
                item["excerpt"],
                item["product"],
            ),
        )
        base = selected[0]
        if not public and len(kinds) > 1:
            base["kind"] = "UNKNOWN"
        products = {canonical(item["product"]) for item in selected if item["product"]}
        if len(products) > 1:
            # 단일 상품은 실제 연속 원문 표기 하나만 유지한다. 합성 문자열을 만들지 않는다.
            reasons.append("conflicting_duplicate_advertiser_product")
        if not base["product"]:
            base["product"] = next((item["product"] for item in selected if item["product"]), "")
        indexes = sorted({index for item in selected for index in item["link_indexes"]})
        if len(indexes) > 50:
            reasons.append("duplicate_advertiser_metadata_limit")
        base["link_indexes"] = indexes[:50]
        base["links"] = []
        linked = set()
        for index in base["link_indexes"]:
            link = source_links[index]
            if link["url"] not in linked:
                base["links"].append({"url": link["url"], "source": link["source"]})
                linked.add(link["url"])
        aliases = {}
        for item in selected:
            for alias in item["aliases"]:
                aliases.setdefault(canonical(alias["name"]), []).append(alias)
        base["aliases"] = []
        for name in sorted(aliases):
            options = aliases[name]
            if len({alias["kind"] for alias in options}) > 1:
                reasons.append("conflicting_duplicate_advertiser_alias")
                continue
            base["aliases"].append(
                min(
                    options,
                    key=lambda alias: (alias["source_field"], alias["excerpt"], alias["name"]),
                )
            )
        if len(base["aliases"]) > MAX_ALIASES:
            reasons.append("duplicate_advertiser_metadata_limit")
            base["aliases"] = base["aliases"][:MAX_ALIASES]
        keywords = [value for item in selected for value in item["keywords"]]
        base["keywords"] = clean_keywords(keywords, base["name"])
        if len({canonical(value).replace(" ", "") for value in keywords}) > len(base["keywords"]):
            reasons.append("duplicate_advertiser_metadata_limit")
        clean.append(base)
    return clean, reasons, ambiguous


def normalize_advertisers(items, source_links):
    """검증된 동일 명칭과 typed alias만 정리한다. URL·접두사로 관계를 추정하지 않는다."""
    clean = [
        {
            **item,
            "aliases": list(item["aliases"]),
            "keywords": list(item["keywords"]),
            "link_indexes": list(item["link_indexes"]),
            "links": list(item["links"]),
        }
        for item in items
    ]
    clean, reasons, ambiguous = _coalesce_primary(clean, source_links)
    for item in clean:
        parent = canonical(item["name"])
        aliases = [
            alias
            for alias in item["aliases"]
            if parent not in ambiguous and canonical(alias["name"]) not in ambiguous
        ]
        if len(aliases) != len(item["aliases"]):
            reasons.append("ambiguous_advertiser_alias")
        item["aliases"] = aliases
        item["promoted_names"] = [item["name"], *[alias["name"].strip() for alias in aliases]]
    # 동명 범위가 여러 개면 이름→단일 후보 사전과 별칭 흡수에 참여시키지 않는다.
    primary = {
        canonical(item["name"]): item for item in clean if canonical(item["name"]) not in ambiguous
    }
    claims = {}
    for parent, item in primary.items():
        for alias in item["aliases"]:
            claims.setdefault(canonical(alias["name"]), set()).add(parent)
    blocked = set()
    for child, parents in claims.items():
        if len(parents) > 1:
            for parent in parents:
                blocked.add((parent, child))
                reasons.append("conflicting_advertiser_alias")
    graph = {
        parent: {
            canonical(alias["name"])
            for alias in item["aliases"]
            if (parent, canonical(alias["name"])) not in blocked
        }
        for parent, item in primary.items()
    }

    def reaches(start, target):
        pending, visited = [start], set()
        while pending:
            node = pending.pop()
            if node == target:
                return True
            if node not in visited:
                visited.add(node)
                pending.extend(graph.get(node, ()))
        return False

    for parent, children in graph.items():
        for child in children:
            if reaches(child, parent):
                blocked.add((parent, child))
                reasons.append("cyclic_advertiser_alias")
    direct = {
        parent: {child for child in children if (parent, child) not in blocked}
        for parent, children in graph.items()
    }
    # A→B→C를 직접 확인되지 않은 A→C로 평탄화하지 않는다.
    nested = {child for children in direct.values() for child in children if direct.get(child)}
    for parent, children in direct.items():
        for child in children:
            if parent in nested or child in nested:
                blocked.add((parent, child))
                reasons.append("nested_advertiser_alias")
            elif (
                child in primary
                and primary[child]["kind"] in PUBLIC_KINDS
                and primary[parent]["kind"] not in PUBLIC_KINDS
            ):
                blocked.add((parent, child))
                reasons.append("conflicting_advertiser_alias_role")
    removed = set()
    for parent, item in primary.items():
        aliases = []
        for alias in item["aliases"]:
            child = canonical(alias["name"])
            if (parent, child) in blocked:
                continue
            duplicate = primary.get(child)
            if (
                duplicate is not None
                and item["kind"] in PUBLIC_KINDS
                and duplicate["kind"] in PUBLIC_KINDS
            ):
                indexes = list(dict.fromkeys(item["link_indexes"] + duplicate["link_indexes"]))
                if len(indexes) > 50:
                    reasons.append("advertiser_alias_metadata_limit")
                    continue
                item["link_indexes"] = indexes
                linked = {link["url"] for link in item["links"]}
                for link in duplicate["links"]:
                    if link["url"] not in linked:
                        item["links"].append(link)
                        linked.add(link["url"])
                item["keywords"] = clean_keywords(
                    item["keywords"] + duplicate["keywords"], item["name"]
                )
                if not item["product"]:
                    item["product"] = duplicate["product"]
                removed.add(child)
            aliases.append(alias)
        item["aliases"] = aliases
        item["promoted_names"] = [item["name"], *[alias["name"].strip() for alias in aliases]]
    return [item for item in clean if canonical(item["name"]) not in removed], reasons


def link_scope(url):
    parsed = urlsplit(url)
    host = parsed.netloc.lower().removeprefix("www.")
    # 공식 도메인이라고 추정하지 않는다. 공유 호스팅·입점 경로도 원문 그대로 구분한다.
    return host + parsed.path.rstrip("/") + ("?" + parsed.query if parsed.query else "")


def identity_scopes(links, channel_id):
    scopes = sorted({scope for link in links if (scope := link_scope(link["url"]))})
    return scopes if scopes else ["channel:" + channel_id]


def observed_identity(name, links, channel_id):
    """정확한 홍보명과 안내 호스트 또는 제작자 범위를 사용한다. 법인을 추정하지 않는다."""
    return fingerprint(
        ["youtube-advertiser-v2", canonical(name), identity_scopes(links, channel_id)]
    )


def identity_anchor(name, scope):
    return fingerprint(["youtube-advertiser-anchor-v2", canonical(name), scope])


def name_key(value):
    """대소문자·NFKC·공백만 정규화한 광고주명 키. 의미상 같은 법인은 추정하지 않는다."""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", value).lower())


def invalid_brand_name(name):
    key = name_key(name)
    return len(key) < 2 or re.fullmatch(r"[\W\d_]+", key) is not None


def same_channel_name(name, channel_name):
    """작성 채널명과 광고주명이 정규화 후 완전히 같은 구조적 사실만 본다. 의미 판정은 모델이 한다."""
    brand, channel = name_key(name), name_key(channel_name or "")
    return bool(brand) and brand == channel


def names_overlap(name, channel_name):
    """광고주명과 채널명이 같거나 한쪽이 다른 쪽을 포함하는 구조적 관계. 자체 여부는 판정하지 않는다."""
    brand, channel = name_key(name), name_key(channel_name or "")
    if len(brand) < 2 or len(channel) < 2:
        return False
    return brand in channel or channel in brand


def relation_hold_reason(record, item):
    """결정적으로 보류하는 구조적 사유만 둔다. 자체 채널·자체 운영 같은 의미 판정은 모델의 SELF_PROMO가 맡는다."""
    if invalid_brand_name(item["name"]):
        return "invalid_name"
    if same_channel_name(item["name"], record.get("channel_name")):
        return "self_channel"
    return None
