"""광고주 요청과 협업 조건이 공유하는 선택형 분류와 검증."""

import re
from datetime import date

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

# 협업 가능 일정과 캠페인 희망 일정은 표시 문자열로 저장한다.
AVAILABILITY_LABELS = {"상시 가능", "제안별 협의"}
SCHEDULE_RANGE = re.compile(r"^(\d{4}-\d{2}-\d{2}) ~ (\d{4}-\d{2}-\d{2})$")
SCHEDULE_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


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
