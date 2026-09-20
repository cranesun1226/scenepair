"""광고주 요청과 유튜버 협업 조건이 공유하는 선택형 분류와 검증."""

import re
from datetime import date

# 광고주 요청의 업종과 유튜버의 협업 가능·제외 업종이 같은 분류를 사용한다.
CATEGORIES = [
    "뷰티·패션",
    "테크·가전·IT",
    "식품·음료",
    "건강·운동",
    "생활·리빙",
    "게임",
    "여행·아웃도어",
    "육아·키즈",
    "교육·자기계발",
    "금융·재테크",
    "반려동물",
    "자동차",
    "엔터테인먼트·미디어",
    "기타",
]

# 실제 YouTube 광고 협업 유형. 단가·제작 구조가 달라 분리해 받는다.
CONTENT_FORMATS = [
    "롱폼 영상 PPL",
    "브랜디드 전용 영상",
    "Shorts",
    "상관 없음",
]

CAMPAIGN_OBJECTIVES = [
    "브랜드·제품 인지도",
    "제품 리뷰·구매 유도",
    "신제품·서비스 런칭",
    "채널 방문·가입 유도",
    "기타",
]

CAMPAIGN_DELIVERABLES_MAX_LENGTH = 5000
CAMPAIGN_RIGHTS_MAX_LENGTH = 1000
MAX_DRAFT_CAMPAIGNS = 10
MAX_CAMPAIGNS_PER_BUSINESS = 200

# 직접 거래의 하루·분당 상한. DB 행 수로 세어 프로세스 수와 무관하게 적용한다.
MAX_APPLICATIONS_PER_DAY = 10
MAX_BUSINESS_PROPOSALS_PER_DAY = 10
MAX_PITCHES_PER_DAY = 10
MAX_REPORTS_PER_DAY = 20
MAX_MESSAGES_PER_MINUTE = 20

# 크리에이터 지원의 기업 검토 기한.
APPLICATION_REVIEW_DAYS = 14

# 이전 자유 입력값을 새 분류로 연결한다.
LEGACY_FORMATS = {"YouTube 롱폼 PPL": "롱폼 영상 PPL"}

# 협업 가능 일정과 캠페인 희망 일정은 표시 문자열로 저장한다.
AVAILABILITY_LABELS = {"상시 가능", "제안별 협의"}
SCHEDULE_RANGE = re.compile(r"^(\d{4}-\d{2}-\d{2}) ~ (\d{4}-\d{2}-\d{2})$")
SCHEDULE_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def split_list(value):
    """쉼표로 연결된 선택값을 목록으로 돌려준다. 이전 표기는 새 분류로 바꾼다."""
    items = [item.strip() for item in str(value or "").split(",") if item.strip()]
    return [LEGACY_FORMATS.get(item, item) for item in items]


def join_list(items):
    return ", ".join(dict.fromkeys(items))


def valid_availability(value):
    """상시 가능·협의 또는 `시작일 ~ 종료일` 범위만 허용한다."""
    value = str(value or "").strip()
    if value in AVAILABILITY_LABELS:
        return True
    match = SCHEDULE_RANGE.fullmatch(value)
    if not match:
        return False
    try:
        start, end = date.fromisoformat(match.group(1)), date.fromisoformat(match.group(2))
    except ValueError:
        return False
    return start <= end


def valid_schedule(value):
    """협의·특정일·기간 지정 표현만 허용한다."""
    value = str(value or "").strip()
    if value in {"협의", "상시 가능"}:
        return True
    if SCHEDULE_DATE.fullmatch(value):
        try:
            date.fromisoformat(value)
            return True
        except ValueError:
            return False
    match = SCHEDULE_RANGE.fullmatch(value)
    if not match:
        return False
    try:
        return date.fromisoformat(match.group(1)) <= date.fromisoformat(match.group(2))
    except ValueError:
        return False
