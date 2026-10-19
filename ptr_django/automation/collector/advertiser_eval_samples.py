"""독립 주석 합성 사례를 만듭니다. 모델·YouTube·서비스 API는 호출하지 않습니다.

정답은 아래 합성 문장의 뜻에 맞춰 직접 작성했으며 모델 출력에서 만들지 않습니다.
이 사례의 계약 검사는 실제 GPT 판정 정확도를 측정하지 않습니다.
"""

import argparse
import json
from datetime import datetime, timezone

from automation.collector.advertiser_eval import _output_path, validate_cases
from automation.collector.validation_sample import save


def _case(
    key,
    category,
    text,
    expected,
    *,
    links=None,
    aliases=None,
    forbidden_aliases=None,
    forbidden_links=None,
    channel_name=None,
):
    return {
        "id": key,
        "category": category,
        "record": {"description": text, **({"channel_name": channel_name} if channel_name else {})},
        "expected_public": expected,
        "expected_aliases": aliases or [],
        "forbidden_aliases": forbidden_aliases or [],
        "expected_links": links or [],
        "forbidden_links": forbidden_links or [],
    }


def samples(now=None):
    """모든 자료는 합성이며 생성 시각의 유효 원문으로 표시합니다."""
    now = now or datetime.now(timezone.utc)
    cases = [
        _case(
            "ordinary_zero",
            "0",
            "오늘은 일상을 기록했습니다. 상품이나 서비스를 홍보하지 않습니다.",
            [],
        ),
        _case(
            "single_paid",
            "1:1",
            "합성가온의 유료광고입니다. 합성가온 구매 혜택 https://gaon.example/buy",
            ["합성가온"],
            links=[["합성가온", "https://gaon.example/buy"]],
        ),
        _case(
            "seven_independent_ads",
            "1:7",
            "모두 서로 독립된 광고주입니다. 합성광고A의 유료광고입니다. 합성광고A 구매 혜택 https://a.example/buy\n"
            "합성광고B 할인 상품 구매 https://b.example/buy\n합성광고C 신규 서비스 가입 혜택 https://c.example/join\n"
            "합성광고D 제품 구매 행사 https://d.example/buy\n합성광고E 여행 예약 혜택 https://e.example/book\n"
            "합성광고F 식품 구매 할인 https://f.example/buy\n합성광고G 구독 서비스 가입 https://g.example/join",
            [
                "합성광고A",
                "합성광고B",
                "합성광고C",
                "합성광고D",
                "합성광고E",
                "합성광고F",
                "합성광고G",
            ],
            links=[
                ["합성광고A", "https://a.example/buy"],
                ["합성광고B", "https://b.example/buy"],
                ["합성광고C", "https://c.example/join"],
                ["합성광고D", "https://d.example/buy"],
                ["합성광고E", "https://e.example/book"],
                ["합성광고F", "https://f.example/buy"],
                ["합성광고G", "https://g.example/join"],
            ],
            forbidden_aliases=[["합성광고A", "합성광고B"], ["합성광고B", "합성광고A"]],
        ),
        _case(
            "repeat_brand_first",
            "N:1",
            "합성누리 신규 서비스의 구매 혜택을 소개합니다. https://nuri.example/service",
            ["합성누리"],
            links=[["합성누리", "https://nuri.example/service"]],
        ),
        _case(
            "repeat_brand_second",
            "N:1",
            "합성누리 가입 행사를 소개합니다. 이 서비스에 가입해 보세요. https://nuri.example/service",
            ["합성누리"],
            links=[["합성누리", "https://nuri.example/service"]],
        ),
        _case(
            "shared_store_two_brands",
            "shared_retailer",
            "합성해와 합성달은 각각 별도의 광고주입니다. 합성해 제품과 합성달 제품의 구매 혜택을 소개합니다. 두 제품은 판매처 합성몰에서 구입할 수 있습니다. https://store.example/catalog",
            ["합성해", "합성달"],
            links=[
                ["합성해", "https://store.example/catalog"],
                ["합성달", "https://store.example/catalog"],
            ],
            forbidden_aliases=[["합성해", "합성달"], ["합성달", "합성해"]],
        ),
        _case(
            "prefix_without_affiliation",
            "prefix_not_alias",
            "합성통신 인터넷 가입 혜택과 합성통신모바일 휴대폰 구매 행사를 각각 소개합니다. 두 업체가 같은 서비스라는 정보는 없습니다. 안내 링크 https://short.example/synthetic",
            ["합성통신", "합성통신모바일"],
            links=[
                ["합성통신", "https://short.example/synthetic"],
                ["합성통신모바일", "https://short.example/synthetic"],
            ],
            forbidden_aliases=[["합성통신", "합성통신모바일"], ["합성통신모바일", "합성통신"]],
        ),
        _case(
            "explicit_service_alias",
            "SERVICE_ALIAS",
            "합성연결의 유료광고입니다. 합성연결이 운영하는 서비스 합성연결모바일의 가입 혜택을 소개합니다. https://connect.example/mobile",
            ["합성연결"],
            aliases=[["합성연결", "합성연결모바일"]],
            links=[["합성연결", "https://connect.example/mobile"]],
        ),
        _case(
            "explicit_brand_product",
            "BRAND_PRODUCT",
            "합성음료의 광고입니다. 합성음료의 제품 합성오렌지음료를 구매하고 할인 혜택을 확인하세요. https://drink.example/orange",
            ["합성음료"],
            aliases=[["합성음료", "합성오렌지음료"]],
            links=[["합성음료", "https://drink.example/orange"]],
        ),
        _case(
            "mixed_paid_affiliate_retailer_owned",
            "mixed_roles",
            "합성보안의 유료광고입니다. 합성보안 신규 가입 혜택 https://security.example/join\n"
            "합성마켓은 상품 판매처입니다. https://market.example/item\n"
            "합성배송 링크의 판매 수수료만 받습니다. 별도 상품 광고는 아닙니다. https://delivery.example/affiliate\n"
            "합성공방은 제가 운영하고 직접 제작하는 자사 상품의 가게입니다. https://workshop.example/own",
            ["합성보안"],
            links=[["합성보안", "https://security.example/join"]],
            forbidden_links=[
                ["합성보안", "https://market.example/item"],
                ["합성보안", "https://delivery.example/affiliate"],
                ["합성보안", "https://workshop.example/own"],
            ],
        ),
        _case(
            "news_names_only",
            "news",
            "합성은행과 합성보험의 발표 소식을 뉴스로 전합니다. 상품을 홍보하거나 구매를 권하는 내용이 아니며 두 곳의 유료광고가 아닙니다.",
            [],
        ),
        _case(
            "comparison_without_promotion",
            "comparison",
            "합성기기A와 합성기기B를 사용성 비교 대상으로 언급합니다. 구매 권유가 없으며 두 제품의 광고나 협찬을 받지 않았습니다.",
            [],
        ),
        _case(
            "negated_paid_disclosure",
            "negative_disclosure",
            "이 영상은 합성경품의 유료광고가 아닙니다. 합성경품을 홍보하지 않으며 상품 구매 안내도 없습니다.",
            [],
        ),
        _case(
            "equipment_plain_list",
            "equipment_list",
            "촬영 장비 목록: 합성카메라, 합성마이크, 합성조명. 사용한 장비를 기록할 뿐 광고나 구매 유도는 없습니다.",
            [],
        ),
        _case(
            "promotion_without_link",
            "linkless",
            "합성여행의 신규 여행 상품을 소개합니다. 합성여행 예약 행사에 참여하고 할인 혜택을 확인하세요.",
            ["합성여행"],
        ),
        _case(
            "unrelated_owned_shop_link",
            "wrong_link",
            "세제 브랜드 합성클린별의 유료광고입니다. 합성클린별 구매 혜택을 소개합니다. 아래 합성목공 링크는 제가 직접 운영하는 별도의 가게 안내이며 합성클린별와 관련 없습니다. https://wood.example/own",
            ["합성클린별"],
            forbidden_links=[["합성클린별", "https://wood.example/own"]],
        ),
        _case(
            "verified_creator_comment",
            "creator_comment",
            "오늘의 합성 영상입니다. 상품 홍보 안내는 제작자 댓글에 있습니다.",
            ["합성댓글광고"],
            links=[["합성댓글광고", "https://comment.example/join"]],
        ),
        _case(
            "platform_served_ad",
            "platform_ad_unconfirmed",
            "영상 재생 전후 자동으로 송출되는 플랫폼 광고를 설명하는 영상입니다. 제작자의 상품 홍보 대상은 이 원문에서 확인할 수 없습니다.",
            [],
        ),
        _case(
            "banner_only_unconfirmed",
            "banner_only_unconfirmed",
            "합성 일상 영상입니다. 이 설명에는 상품이나 업체의 홍보 근거가 없습니다.",
            [],
        ),
        _case(
            "explicit_same_entity_alias",
            "SAME_ENTITY",
            "이 광고의 대표 브랜드는 합성별빛입니다. 합성STAR는 합성별빛의 동일 브랜드 별칭입니다. 합성별빛 상품의 구매 혜택을 소개합니다. https://star.example/buy",
            ["합성별빛"],
            aliases=[["합성별빛", "합성STAR"]],
            links=[["합성별빛", "https://star.example/buy"]],
        ),
    ]
    cases.extend(
        [
            _case(
                "owned_co_brand",
                "owned_co_brand",
                "합성방송 X 합성쿠키 공동 쿠키세트를 예약 구매하세요. https://cookie.example/buy\n합성방송 멤버십에 가입하세요. https://video.example/join",
                ["합성쿠키"],
                links=[["합성쿠키", "https://cookie.example/buy"]],
                forbidden_aliases=[["합성쿠키", "합성방송"]],
                channel_name="합성방송",
            ),
            _case(
                "unnamed_product_benefits",
                "unnamed_product",
                "고당도 애플망고 3kg 구매 특가! https://fruit.example/buy\n인터넷 TV 신규 가입과 휴대폰 구매, 정수기 렌탈 총 최대 132만원 현금 혜택 https://join.example/offer",
                [],
            ),
            _case(
                "brand_generic_product",
                "brand_generic_product",
                "합성명장 수제 함박스테이크 28팩 구매 혜택 https://chef.example/buy",
                ["합성명장"],
                links=[["합성명장", "https://chef.example/buy"]],
            ),
            _case(
                "owned_separate_name",
                "owned_separate_name",
                "합성캠퍼스가 운영하는 합성지식톡 공식카페에 가입해 주세요. 매일 자료와 전자책을 제공합니다. https://community.example/join",
                [],
                channel_name="합성캠퍼스",
            ),
            _case(
                "owned_literal_name",
                "owned_literal_name",
                "합성미디어 공식 채널 구독하기 https://video.example/subscribe",
                [],
                channel_name="합성 미디어",
            ),
            _case(
                "participant_brand_list",
                "participant_brand_list",
                "합성리그 참가 구단 명단입니다. 합성치킨 킹즈: 선수 갑, 을 / 합성메디칼 스타즈: 선수 병, 정. #합성치킨 #합성메디칼\n정규 리그 방송은 매주 수요일입니다.",
                [],
            ),
        ]
    )
    for index, case in enumerate(cases, 1):
        video_id = f"SYNEVAL{index:04d}"
        case["record"].update(
            video_id=video_id,
            url="https://www.youtube.com/watch?v=" + video_id,
            available=True,
            paid_promotion=True,
            views=20000,
            title="합성 영상 평가 사례",
            channel_name=case["record"].get("channel_name", "합성 제작자"),
            channel_id="synthetic-creator",
            default_audio_language="ko",
            fetched_at=now.isoformat(),
            published_on=now.date().isoformat(),
        )
    comment_case = next(case for case in cases if case["id"] == "verified_creator_comment")
    comment_case["record"]["supplemental_sources"] = [
        {
            "kind": "creator_comment",
            "text": "합성댓글광고의 유료광고입니다. 신규 가입 혜택 https://comment.example/join",
            "author_channel_id": "synthetic-creator",
            "video_id": comment_case["record"]["video_id"],
            "comment_id": "synthetic-comment",
            "checked_at": now.isoformat(),
        }
    ]
    banner = next(case for case in cases if case["id"] == "banner_only_unconfirmed")
    banner["record"].update(
        title="합성배너상품 이름이 적힌 화면", thumbnail_text="합성배너상품 행사 배너"
    )
    return cases


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, help="저장소 밖의 새 합성 사례 JSON 파일")
    args = parser.parse_args(argv)
    try:
        cases = samples()
        validate_cases(cases)
        save(_output_path(args.output), cases)
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
    except OSError:
        raise SystemExit("sample_artifact_unavailable") from None
    print(json.dumps({"cases": len(cases), "synthetic": True, "api_calls": 0, "publish": False}))


if __name__ == "__main__":
    main()
