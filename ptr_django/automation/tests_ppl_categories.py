from django.test import SimpleTestCase

from .ppl_categories import classify_relation


class ProductCategoryTests(SimpleTestCase):
    def test_product_boundary_and_service_precedence(self):
        for product, expected in [
            ("휴대폰 보험", ("insurance",)),
            ("맞춤형 보험 리모델링", ("insurance",)),
            ("해외 여행 eSIM 요금제", ("telecom",)),
            ("김치냉장고", ("appliances",)),
            ("캠핑카", ("automotive",)),
            ("커피머신", ("appliances",)),
            ("반려동물 간식", ("pets",)),
            ("게임 앱", ("games",)),
            ("게임용 키보드", ("electronics",)),
            ("OTT 구독", ("content",)),
            ("선 크림", ("beauty",)),
            ("콜라겐 슈가 스크럽", ("beauty",)),
            ("발톱 영양제", ("beauty",)),
            ("전자레인지 선반", ("furniture",)),
            ("조명 클래스", ("education",)),
        ]:
            with self.subTest(product=product):
                self.assertEqual(
                    classify_relation(product=product, excerpt=f"광고제품: {product}"), expected
                )

    def test_context_and_other_sponsors_do_not_classify_target(self):
        self.assertEqual(
            classify_relation(
                product="봄날 세럼",
                keywords=["여행", "세럼"],
                excerpt="여행 영상입니다.\n봄날 세럼 광고\n다른 호텔 광고",
                brand="봄날",
            ),
            ("beauty",),
        )
        self.assertEqual(
            classify_relation(
                product="새상품",
                keywords=["게임"],
                excerpt="새상품을 홍보합니다.\n다른회사의 게임을 소개합니다.",
                brand="새상품",
            ),
            (),
        )
        self.assertEqual(classify_relation(product="세럼", excerpt="다른 제품 소개"), ())
        self.assertEqual(
            classify_relation(
                keywords=["할인", "가입", "이벤트"],
                excerpt="상점 할인 가입 이벤트",
                brand="상점이름",
            ),
            (),
        )

    def test_keyword_requires_source_near_target(self):
        self.assertEqual(
            classify_relation(
                product="푸른이름",
                brand="푸른이름",
                keywords=["게임"],
                excerpt="푸른이름 모바일 게임을 다운로드하세요",
            ),
            ("games",),
        )
        self.assertEqual(
            classify_relation(
                product="푸른이름",
                brand="푸른이름",
                keywords=["게임"],
                excerpt="푸른이름을 소개합니다.\n무관한 게임 이야기",
            ),
            (),
        )

    def test_two_distinct_products_can_have_two_fields(self):
        self.assertEqual(
            classify_relation(
                product="세럼과 로봇청소기", excerpt="세럼과 로봇청소기를 홍보합니다"
            ),
            ("beauty", "appliances"),
        )

    def test_cosmetic_ingredients_are_not_edible_supplements(self):
        self.assertEqual(
            classify_relation(
                brand="합성브랜드",
                keywords=["유산균", "미스트"],
                excerpt="합성브랜드 유산균 미스트 화장품을 소개합니다",
            ),
            ("beauty",),
        )
        self.assertEqual(
            classify_relation(
                product="세럼과 콜라겐 영양제", excerpt="세럼과 콜라겐 영양제를 소개합니다"
            ),
            ("beauty", "supplements"),
        )

    def test_book_titles_and_course_giveaways_use_the_promoted_product(self):
        self.assertEqual(
            classify_relation(
                product="주식 매매법",
                keywords=["주식", "도서"],
                excerpt="신간 도서 주식 매매법 구매 링크",
            ),
            ("books",),
        )
        self.assertEqual(
            classify_relation(
                product="무료강의",
                keywords=["강의", "전자책"],
                excerpt="무료강의 수강 후 무료전자책 증정",
            ),
            ("education",),
        )
        self.assertEqual(
            classify_relation(
                product="킬러들의 쇼핑몰",
                keywords=["드라마"],
                excerpt="드라마 킬러들의 쇼핑몰을 시청하세요",
            ),
            ("content",),
        )
