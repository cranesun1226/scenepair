import pytest

from automation.collector.ad_detector import (  # noqa: E402
    evidence_excerpt,
    extract_advertisers,
    is_paid_ad,
)


def test_strong_keyword_paid_ad():
    ok, kw = is_paid_ad("신상 리뷰", "이 영상은 유료광고를 포함하고 있습니다.")
    assert ok and "유료광고" in kw


def test_hashtag_ad():
    ok, kw = is_paid_ad("다이어트 브이로그", "오늘 식단 공유해요 #광고 #내돈내산아님")
    assert ok


def test_provided_product():
    ok, _ = is_paid_ad("제목", "본 제품은 브랜드로부터 제공받아 제작했습니다.")
    assert ok


def test_plain_review_is_not_ad():
    ok, _ = is_paid_ad("내돈내산 리뷰", "직접 구매한 내돈내산 후기입니다.")
    assert not ok


def test_negation_is_not_ad():
    ok, _ = is_paid_ad("솔직 리뷰", "광고 아님, 협찬 아님 주의하세요.")
    assert not ok


def test_bare_gonggeuk_word_alone_is_not_ad():
    # '제공' 단독은 오탐 방지를 위해 광고로 보지 않는다
    ok, _ = is_paid_ad("정보 공유", "유익한 정보를 제공합니다.")
    assert not ok


def test_weak_keyword_with_context_is_ad():
    ok, kw = is_paid_ad("협찬 리뷰", "브랜드 협찬으로 제작된 영상입니다.")
    assert ok and "협찬" in kw


def test_hashtag_brand_without_sponsorship_relation_is_not_extracted():
    description = "후기 #삼성전자 #광고 #협찬"
    assert is_paid_ad("제목", description)[0]
    assert extract_advertisers("제목", description) == []


def test_extract_bracket_brand():
    brands = extract_advertisers("[나이키] 광고 영상", "운동화 리뷰입니다 #광고")
    assert "나이키" in brands


def test_evidence_excerpt_contains_keyword_line():
    excerpt = evidence_excerpt("t", "첫줄\n유료광고 포함 영상입니다\n마지막줄", ["유료광고"])
    assert "유료광고" in excerpt


@pytest.mark.parametrize(
    "text",
    [
        "Apple 신제품 사용 후기",
        "pineapple 먹방",
        "This review is unsponsored.",
        "유료광고가 아닙니다. 직접 구매했습니다.",
        "유료 광고를 포함하지 않습니다.",
        "이 영상은 유료광고를 포함하고 있지 않습니다.",
        "유료광고 없이 제작한 영상입니다.",
        "협찬을 받지 않았습니다.",
        "광고도 협찬도 없습니다.",
        "This video does not include paid promotion.",
        "This video is not sponsored by Nike.",
        "직접 구매한 후기 #광고아님",
        "#유료광고아님 #협찬없음",
        "광고주를 찾는 방법 #광고주모집",
        "협찬 관련 문의는 받지 않습니다. #내돈내산",
        "광고/협찬 문의: business@example.com",
        "협찬 문의는 이메일로 부탁드립니다.",
        "제휴 제안: business@example.com",
    ],
)
def test_non_ad_text_is_not_mistaken_for_disclosure(text):
    assert is_paid_ad("", text) == (False, [])


@pytest.mark.parametrize(
    "text",
    [
        "이번 영상에는 PPL이 포함되어 있습니다.",
        "#유료광고포함 #나이키",
        "본 영상은 Nike의 paid promotion을 포함합니다.",
        "다른 제품은 내돈내산입니다. 나이키에서 협찬받았습니다.",
        "내돈내산이 아닙니다. 브랜드 협찬으로 제작했습니다.",
        "협찬 아님이라고 오해하지만, 본 영상은 유료광고를 포함합니다.",
        "Apple 리뷰입니다. 이 영상은 유료광고를 포함합니다.",
        "광고/협찬 문의: business@example.com\n삼성전자에서 협찬받았습니다.",
    ],
)
def test_real_disclosure_is_preserved(text):
    assert is_paid_ad("", text)[0]


@pytest.mark.parametrize(
    ("description", "expected"),
    [
        ("삼성전자에서 협찬받았습니다.", "삼성전자"),
        ("삼성전자로부터 제공받아 제작했습니다.", "삼성전자"),
        ("나이키와 함께 제작한 유료광고입니다.", "나이키"),
        ("이 영상은 나이키의 유료광고를 포함합니다.", "나이키"),
        ("This video is sponsored by Nike.", "Nike"),
        ("Nike의 paid promotion을 포함합니다.", "Nike"),
        ("화웨이 협찬 영상입니다.", "화웨이"),
        ("화웨이에서 협찬받았습니다.", "화웨이"),
    ],
)
def test_extract_brand_without_disclosure_particles(description, expected):
    assert extract_advertisers("", description)[0] == expected


def test_explicit_brand_is_prioritized_over_unrelated_hashtags():
    description = "#서울 #제주 #부산 #인천 #대구\n삼성전자에서 협찬받았습니다."
    assert extract_advertisers("", description) == ["삼성전자"]


def test_disclosure_hashtag_does_not_identify_an_advertiser():
    description = "#서울 #제주 #부산 #인천 #대구\n#광고 #나이키"
    assert extract_advertisers("", description, limit=1) == []


def test_hashtags_next_to_paid_disclosure_are_not_advertiser_evidence():
    description = "유료광고 포함 #운동 #다이어트 #헬스 #건강 #루틴 #나이키"
    assert extract_advertisers("", description) == []


def test_disclosure_on_next_line_does_not_turn_previous_word_into_brand():
    description = "유료광고배너 포함\n유료광고\n#리니지m"
    assert extract_advertisers("", description) == []
    assert extract_advertisers("", "나이키\n유료광고 포함") == []


def test_brand_candidates_are_deduplicated_case_insensitively():
    assert extract_advertisers("[Nike] 광고", "This video is sponsored by NIKE. #Nike") == ["Nike"]


def test_negation_hashtags_are_not_brand_candidates():
    assert extract_advertisers("", "#광고아님 #협찬없음 #내돈내산아님") == []


def test_nonpositive_brand_limit_returns_no_candidates():
    assert extract_advertisers("", "나이키의 유료광고입니다.", limit=0) == []
    assert extract_advertisers("", "나이키의 유료광고입니다.", limit=-1) == []


@pytest.mark.parametrize("hashtag", ["#PPL", "#협찬포함", "#브랜디드", "#제휴"])
def test_disclosure_hashtags_are_not_brand_candidates(hashtag):
    description = f"{hashtag} #나이키"
    assert is_paid_ad("", description)[0]
    assert extract_advertisers("", description) == []


def test_bulldog_banner_disclosure_does_not_identify_games_or_channel(bulldog_video):
    title, description = bulldog_video["title"], bulldog_video["description"]
    ok, keywords = is_paid_ad(title, description)
    assert ok and "유료광고" in keywords
    assert extract_advertisers(title, description) == []
    assert evidence_excerpt(title, description, keywords) == "유료광고배너 포함"


@pytest.mark.parametrize(
    "description, expected",
    [
        ("지지페이에서 협찬받았습니다. #리니지m #불도그", ["지지페이"]),
        ("리니지M의 유료광고를 포함합니다. #불도그", ["리니지M"]),
    ],
)
def test_named_sponsor_is_retained_when_topic_is_a_game(description, expected):
    assert extract_advertisers("[리니지M] 플레이 영상", description) == expected


def test_evidence_excludes_negated_and_unrelated_lines():
    description = "Apple 사용 후기\n유료광고가 아닙니다.\n삼성전자에서 협찬받았습니다."
    ok, keywords = is_paid_ad("", description)
    assert ok
    assert keywords == ["협찬"]
    assert evidence_excerpt("", description, keywords) == "삼성전자에서 협찬받았습니다."
