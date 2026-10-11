"""Offline, expiry-aware audit of public PPL topic keywords; no external calls."""

from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import json
import sys
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

UTC = timezone.utc  # noqa: UP017 - the local CLI also supports Python 3.9.

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ptr_django"))
from automation.automatic_contract import keyword_key

DEFAULT_DATA = (
    ROOT / "ptr_django/automation/collector/research-data/ppl-20261011/videos.jsonl.gz"
)
# Exploratory exact-keyword mappings, not a classifier or ground truth.
CANDIDATES = {
    "게임": "게임 모바일게임 mmorpg rpg pc게임 온라인게임 콘솔게임 퍼즐게임 캐주얼게임 게임앱",
    "뷰티": "화장품 선크림 자외선차단제 세럼 크림 스킨케어 피부관리 샴푸 립스틱 메이크업 쿠션 마스크팩 향수 클렌저 토너 에센스 미스트",
    "식품·음료": "식품 과일 한우 소고기 치킨 간식 쿠키 커피 음료 초콜릿 라면 김치 빵 떡 식사 배달음식 밀키트 생수 맥주 주류 와인",
    "건강·영양": "건강식품 건강기능식품 영양제 단백질 프로틴 유산균 비타민 오메가3 홍삼 보충제",
    "통신": "인터넷 통신 인터넷가입 요금제 알뜰폰 iptv 광인터넷 통신요금 휴대폰요금",
    "전자·가전": "전자제품 가전 키보드 마우스 모니터 노트북 이어폰 헤드폰 청소기 냉장고 에어컨 스마트폰 휴대폰 정수기 공기청정기",
    "금융·보험": "보험 운전자보험 자동차보험 생명보험 투자 증권 주식 펀드 예금 적금 대출 신용카드 가상자산 코인 거래소",
    "패션": "의류 패션 신발 운동화 가방 안경 선글라스 시계 주얼리 액세서리 속옷 모자",
    "생활·주거": "생활용품 인테리어 리모델링 가구 침대 매트리스 의자 주택 부동산 아파트 세제 주방용품",
    "교육·도서": "도서 책 강의 교육 영어 학습 학습지 출판 자격증 온라인강의",
    "여행·레저": "여행 캠핑 캠핑카 낚시 골프 숙박 호텔 항공권 관광 텐트 리조트",
    "자동차": "자동차 차량 타이어 중고차 전기차 자동차용품 자동차정비",
    "콘텐츠·스포츠": "야구 축구 구단 당구 방송 스트리밍 스포츠 예능 문자중계 경기분석 음악 공연 스포츠분석 웹툰 영화 드라마",
    "의료": "치과 임플란트 백내장 병원 안과 치아교정 건강검진",
    "반려동물": "반려동물 사료 강아지사료 고양이사료 펫 반려견 반려묘",
}
ACTION = {
    "사전예약",
    "무료배송",
    "구매",
    "할인",
    "다운로드",
    "증정",
    "신청",
    "문의",
    "체험",
    "경품",
    "주문",
    "상담",
    "전화주문",
    "세일",
    "지원금",
    "할인쿠폰",
    "사은품",
    "신제품",
    "혜택",
    "쿠폰",
    "구독",
    "예약",
    "제작지원",
    "공동구매",
    "신규가입",
    "가입",
    "추천인",
    "행사",
    "이벤트",
}


def read_rows(path: Path):
    now = datetime.now(UTC)
    with gzip.open(path, "rt", encoding="utf-8") as stream:
        for line in stream:
            row = json.loads(line)
            if (
                row.get("type") == "video"
                and datetime.fromisoformat(row["expires_at"]) > now
            ):
                yield row


def stable(value):
    return hashlib.sha256(value.encode()).hexdigest()


def analyze(path: Path, output: Path):
    rows = list(read_rows(path))
    lookup = {r["video_id"]: r for r in rows}
    assert len(rows) == len(lookup), "Duplicate video IDs"
    visible = {r["video_id"] for r in rows if r["advertisers"]}
    topic_videos = defaultdict(set)
    topic_relations = defaultdict(list)
    spelling = defaultdict(set)
    empty_relations = 0
    relations = []
    for row in rows:
        for position, ad in enumerate(row["advertisers"]):
            relation = {"row": row, "ad": ad, "position": position}
            relations.append(relation)
            if not ad["keywords"]:
                empty_relations += 1
            for word in set(ad["keywords"]):
                key = keyword_key(word)
                if key:
                    topic_videos[key].add(row["video_id"])
                    topic_relations[key].append(relation)
                    spelling[key].add(word)

    def topic_stats(key):
        vids = topic_videos[key]
        ads = defaultdict(set)
        channels = defaultdict(set)
        co = Counter()
        for rel in topic_relations[key]:
            ads[rel["ad"]["advertiser_key"]].add(rel["row"]["video_id"])
        for vid in vids:
            row = lookup[vid]
            if row["channel_id"]:
                channels[row["channel_id"]].add(vid)
            co.update(
                {
                    keyword_key(w)
                    for ad in row["advertisers"]
                    for w in ad["keywords"]
                    if keyword_key(w) != key
                }
            )
        names = {
            r["ad"]["advertiser_key"]: r["ad"]["advertiser"]
            for r in topic_relations[key]
        }
        ranked = sorted(ads.items(), key=lambda x: (-len(x[1]), x[0]))
        return {
            "keyword": key,
            "videos": len(vids),
            "channels": len(channels),
            "advertisers": len(ads),
            "top_advertisers": [
                {"name": names[k], "videos": len(v)} for k, v in ranked[:5]
            ],
            "top_advertiser_share": round(len(ranked[0][1]) / len(vids), 4)
            if ranked
            else 0,
            "top_channel_share": round(
                max(map(len, channels.values()), default=0) / len(vids), 4
            ),
            "co_keywords": co.most_common(12),
        }

    ranked_keys = sorted(topic_videos, key=lambda k: (-len(topic_videos[k]), k))
    top8 = ranked_keys[:8]
    metrics = {
        "source": str(path.relative_to(ROOT)),
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "analyzed_at": datetime.now(UTC).isoformat(),
        "videos": len(rows),
        "visible_videos": len(visible),
        "relations": len(relations),
        "empty_keyword_relations": empty_relations,
        "tagged_videos": len(set().union(*topic_videos.values())),
        "keyword_groups": len(topic_videos),
        "singleton_groups": sum(len(v) == 1 for v in topic_videos.values()),
        "groups_le_5": sum(len(v) <= 5 for v in topic_videos.values()),
        "top40": [topic_stats(k) for k in ranked_keys[:40]],
        "top8_union": len(set().union(*(topic_videos[k] for k in top8))),
        "action_top8_union": len(
            set().union(*(topic_videos[k] for k in top8 if k in ACTION))
        ),
        "top8_pairwise": [
            {
                "a": a,
                "b": b,
                "intersection": len(topic_videos[a] & topic_videos[b]),
                "jaccard": round(
                    len(topic_videos[a] & topic_videos[b])
                    / len(topic_videos[a] | topic_videos[b]),
                    4,
                ),
            }
            for i, a in enumerate(top8)
            for b in top8[i + 1 :]
        ],
        "spelling_variants": [
            {"key": k, "spellings": sorted(v), "videos": len(topic_videos[k])}
            for k, v in spelling.items()
            if len(v) > 1
        ],
        "languages": dict(
            Counter(
                r["default_audio_language"] or r["default_language"] or "unknown"
                for r in rows
                if r["advertisers"]
            )
        ),
        "published_years": dict(
            Counter(
                (r["published_on"] or "unknown")[:4] for r in rows if r["advertisers"]
            )
        ),
    }
    categories = {
        label: {keyword_key(k) for k in words.split()}
        for label, words in CANDIDATES.items()
    }
    category_sets = {
        label: set().union(*(topic_videos[k] for k in keys))
        for label, keys in categories.items()
    }
    metrics["category_candidates"] = [
        {
            "category": label,
            "videos": len(videos),
            "channels": len(
                {lookup[v]["channel_id"] for v in videos if lookup[v]["channel_id"]}
            ),
            "keywords": sorted(k for k in categories[label] if topic_videos[k]),
        }
        for label, videos in sorted(
            category_sets.items(), key=lambda x: (-len(x[1]), x[0])
        )
    ]
    mapped = set().union(*category_sets.values())
    metrics["candidate_coverage"] = {
        "videos": len(mapped),
        "unmapped_visible": len(visible - mapped),
        "multi_category_videos": sum(
            sum(v in s for s in category_sets.values()) > 1 for v in mapped
        ),
    }
    metrics["focused"] = {k: topic_stats(k) for k in ["할인", "가입", "이벤트"]}
    metrics["synonym_groups"] = []
    for label, keys in {
        "게임 제품군": [
            "게임",
            "모바일게임",
            "mmorpg",
            "rpg",
            "온라인게임",
            "pc게임",
            "게임앱",
        ],
        "도서 표기": ["도서", "책"],
        "선크림 표기": ["선크림", "선 크림", "자외선차단제"],
    }.items():
        keys = list(dict.fromkeys(keyword_key(k) for k in keys))
        combined = set().union(*(topic_videos[k] for k in keys))
        metrics["synonym_groups"].append(
            {
                "label": label,
                "videos": len(combined),
                "members": {k: len(topic_videos[k]) for k in keys},
                "beyond_largest": len(combined)
                - max(len(topic_videos[k]) for k in keys),
            }
        )
    snapshot_day = date(2026, 10, 11)
    recent = {
        r["video_id"]
        for r in rows
        if r["advertisers"]
        and r["published_on"]
        and snapshot_day - timedelta(days=6)
        <= date.fromisoformat(r["published_on"])
        <= snapshot_day
    }
    metrics["publication_window"] = {
        "min": min(
            r["published_on"] for r in rows if r["advertisers"] and r["published_on"]
        ),
        "max": max(
            r["published_on"] for r in rows if r["advertisers"] and r["published_on"]
        ),
        "last_7_days_visible": len(recent),
        "last_7_days_top8": [
            {"keyword": k, "videos": len(v & recent)}
            for k, v in sorted(
                topic_videos.items(), key=lambda x: (-len(x[1] & recent), x[0])
            )[:8]
        ],
    }
    eligible_keys = [k for k in ranked_keys if k not in ACTION]
    metrics["stoplist_only_top8"] = [topic_stats(k) for k in eligible_keys[:8]]
    metrics["ambiguities"] = {}
    for key, co_key in [("리모델링", "보험"), ("휴대폰", "인터넷")]:
        rels = topic_relations[key]
        metrics["ambiguities"][key] = {
            "videos": len(topic_videos[key]),
            "relations": len(rels),
            "same_relation_with": co_key,
            "same_relation_count": sum(
                co_key in {keyword_key(w) for w in r["ad"]["keywords"]} for r in rels
            ),
        }
    # Deterministic source review sample; relation-keyword is the sampling unit.
    samples = []
    for key in ["할인", "가입", "이벤트"]:
        pool = {
            f"{r['row']['video_id']}:{r['ad']['advertiser_key']}": r
            for r in topic_relations[key]
        }
        for identity in sorted(pool, key=stable)[:30]:
            rel = pool[identity]
            row, ad = rel["row"], rel["ad"]
            samples.append(
                {
                    "sample_id": key + ":" + identity,
                    "keyword": key,
                    "video_id": row["video_id"],
                    "advertiser": ad["advertiser"],
                    "product": ad["product"],
                    "all_keywords": " | ".join(ad["keywords"]),
                    "title": row["title"],
                    "excerpt": ad["excerpt"],
                    "source_field": ad["source_field"],
                    "review_role": "",
                    "review_category": "",
                    "review_note": "",
                }
            )
    for key in top8:
        # Recent result preview corresponds to production's published-date ordering.
        selected = sorted(
            topic_videos[key],
            key=lambda v: (lookup[v]["published_on"] or "", v),
            reverse=True,
        )[:12]
        metrics.setdefault("recent_previews", {})[key] = [
            {
                "video_id": v,
                "published_on": lookup[v]["published_on"],
                "title": lookup[v]["title"],
                "advertisers": [
                    {
                        "advertiser": a["advertiser"],
                        "product": a["product"],
                        "keywords": a["keywords"],
                    }
                    for a in lookup[v]["advertisers"]
                    if key in {keyword_key(w) for w in a["keywords"]}
                ],
            }
            for v in selected
        ]
    output.mkdir(parents=True, exist_ok=True)
    # Preserve only matching analyst annotations when the expired corpus changes.
    previous_path = output / "review.csv"
    previous = {}
    if previous_path.exists():
        with previous_path.open(encoding="utf-8") as stream:
            previous = {r["sample_id"]: r for r in csv.DictReader(stream)}
    for sample in samples:
        for field in ["review_role", "review_category", "review_note"]:
            sample[field] = previous.get(sample["sample_id"], {}).get(field, "")
    taxonomy = json.loads((ROOT / "scripts/analysis/ppl_taxonomy_v2.json").read_text())
    labels = [category["label"] for category in taxonomy["categories"]]
    ids = [category["id"] for category in taxonomy["categories"]]
    assert len(labels) == len(set(labels)) == len(ids) == len(set(ids))
    assert all(label.isalpha() for label in labels), "분야 이름은 구분 기호 없는 단어"
    assert len(taxonomy["default_ids"]) == 8
    assert len(set(taxonomy["default_ids"])) == 8
    assert set(taxonomy["default_ids"]) <= set(ids)
    assert all(
        rule["category"] in ids and rule["avoid"] in ids
        for rule in taxonomy["boundary_rules"]
    )
    revised = []
    for category in taxonomy["categories"]:
        seeds = {keyword_key(word) for word in category["diagnostic_seed_keywords"]}
        videos = set().union(*(topic_videos[word] for word in seeds))
        revised.append(
            {
                "id": category["id"],
                "label": category["label"],
                "candidate_videos": len(videos),
                "candidate_channels": len(
                    {
                        lookup[video]["channel_id"]
                        for video in videos
                        if lookup[video]["channel_id"]
                    }
                ),
                "matched_seed_keywords": sorted(
                    word for word in seeds if topic_videos[word]
                ),
            }
        )
    metrics["taxonomy_v2_diagnostic"] = {
        "version": taxonomy["taxonomy_version"],
        "caveat": "Exact-keyword diagnostic only; not an accepted classification or display count",
        "categories": revised,
    }
    metrics["manual_review"] = [
        {
            "keyword": key,
            "reviewed": sum(
                r["keyword"] == key and bool(r["review_role"]) for r in samples
            ),
            "roles": dict(
                Counter(
                    r["review_role"]
                    for r in samples
                    if r["keyword"] == key and r["review_role"]
                )
            ),
        }
        for key in ["할인", "가입", "이벤트"]
    ]
    (output / "metrics.json").write_text(
        json.dumps(metrics, ensure_ascii=False, indent=2) + "\n"
    )
    with (output / "review.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(samples[0]))
        writer.writeheader()
        writer.writerows(samples)
    print(
        json.dumps(
            {
                k: metrics[k]
                for k in [
                    "videos",
                    "visible_videos",
                    "relations",
                    "tagged_videos",
                    "keyword_groups",
                    "singleton_groups",
                    "top8_union",
                    "action_top8_union",
                    "candidate_coverage",
                ]
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return metrics


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DEFAULT_DATA)
    parser.add_argument(
        "--output", type=Path, default=DEFAULT_DATA.parent / "topic-analysis"
    )
    args = parser.parse_args()
    analyze(args.data, args.output)
