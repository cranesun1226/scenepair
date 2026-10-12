"""수집기와 Django가 공유하는 원문 정규화. 외부 연결 없이 검증한다."""

import hashlib
import json
import re
import unicodedata
from datetime import datetime, timedelta, timezone

MODEL = "gpt-6-luna"
MAX_CREATOR_SOURCES = 8
MAX_CREATOR_TEXT = 10000


def canonical(value):
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


KEYWORD_LIMIT = 5


def keyword_key(value):
    """띄어쓰기·대소문자만 다른 키워드("선 크림"·"선크림")를 같은 값으로 본다."""
    return "".join(canonical(value).split())


def clean_keywords(values, brand=""):
    """홍보 대상을 설명하는 자유 키워드. 정해진 분류 없이 짧은 일반 명사만 남긴다."""
    if not isinstance(values, list):
        return []
    cleaned, seen = [], set()
    brand_key = keyword_key(brand) if brand else ""
    for value in values:
        if not isinstance(value, str):
            continue
        value = " ".join(unicodedata.normalize("NFKC", value).split())
        key = keyword_key(value)
        if (
            not key
            or len(value) > 20
            or key in seen
            or (brand_key and key == brand_key)
            or re.search(r"https?:|www\.|[@#<>{}]", value)
            or not re.search(r"[^\W\d_]", value)
        ):
            continue
        seen.add(key)
        cleaned.append(value)
        if len(cleaned) == KEYWORD_LIMIT:
            break
    return cleaned


def fingerprint(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def relation_source(record, field):
    if field in {"title", "description"}:
        return record.get(field, "")
    match = re.fullmatch(r"(creator_comment):(\d+)", field)
    if not match:
        return None
    sources = record.get("supplemental_sources", [])
    index = int(match[2])
    if not isinstance(sources, list) or len(sources) > MAX_CREATOR_SOURCES or index >= len(sources):
        return None
    source = sources[index]
    if not isinstance(source, dict) or source.get("kind") != match[1]:
        return None
    try:
        checked = datetime.fromisoformat(source["checked_at"])
        now = datetime.now(timezone.utc)
        if checked.tzinfo is None or not now - timedelta(days=30) < checked <= now + timedelta(
            minutes=5
        ):
            return None
    except (KeyError, TypeError, ValueError):
        return None
    text = source.get("text")
    if not isinstance(text, str) or len(text) > MAX_CREATOR_TEXT:
        return None
    if match[1] == "creator_comment":
        if not record.get("channel_id") or source.get("author_channel_id") != record["channel_id"]:
            return None
        if source.get("video_id") != record.get("video_id"):
            return None
    return text


def valid_video(record):
    return (
        isinstance(record, dict)
        and isinstance(record.get("video_id"), str)
        and bool(re.fullmatch(r"[A-Za-z0-9_-]{11}", record["video_id"]))
        and record.get("url") == "https://www.youtube.com/watch?v=" + record["video_id"]
        and record.get("available") is True
        and record.get("paid_promotion") is True
        and type(record.get("views")) is int
        and record["views"] >= 0
    )


def video_language(record):
    """충돌·짧은 한국어 근거는 보존하되 한국어로 확정하지 않는다."""
    language = record.get("default_audio_language") or record.get("default_language")
    title = record.get("title", "")
    description = record.get("description", "")
    title_korean = bool(re.search(r"[가-힣]", title))
    description_korean = len(re.findall(r"[가-힣]", description))
    if language:
        if isinstance(language, str) and language.lower().split("-")[0] == "ko":
            return "confirmed"
        return "uncertain" if title_korean or description_korean else "outside"
    if title_korean or description_korean >= 30:
        return "confirmed"
    return "uncertain" if description_korean else "outside"


def korean_video(record):
    return video_language(record) == "confirmed"
