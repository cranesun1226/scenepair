"""Versioned review scope; sources are supplied by the server, never invented by a model."""

POLICY_VERSION = "kr-ad-review-2026-10-18"
SOURCES = [
    {
        "id": "disclosure",
        "title": "추천·보증 등에 관한 표시·광고 심사지침",
        "url": "https://www.law.go.kr/admRulLsInfoP.do?admRulSeq=2100000280130",
        "effective_date": "2026-06-01",
        "checked_at": "2026-10-18",
    },
    {
        "id": "claims",
        "title": "표시·광고의 공정화에 관한 법률 제3조",
        "url": "https://law.go.kr/LSW/lsLinkCommonInfo.do?lsJoLnkSeq=1029943739",
        "effective_date": "2025-01-21",
        "checked_at": "2026-10-18",
    },
]
CATEGORIES = {"general", "food", "health", "beauty", "medical", "finance", "alcohol"}
LIMITATIONS = [
    "AI 검수는 게시 승인이나 법률 자문이 아닙니다. 게시 전 담당자가 원본과 최신 기준을 확인해야 합니다.",
    "장면 전환으로 나눈 컷의 대표 이미지와 자막을 분석합니다. 모든 프레임·음향·음악을 확인하지는 않습니다.",
    "설명란·플랫폼 유료광고 설정, 효능 입증자료, 계약·음악·초상권 허락 여부는 별도 확인이 필요합니다.",
    "스캔 PDF의 OCR, 해외 법령 및 업종별 사전심의의 적법성은 자동 판정하지 않습니다.",
]
