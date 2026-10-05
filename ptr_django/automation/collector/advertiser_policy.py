"""독립 도구도 DB/서비스 자격 증명 없이 서버의 목적별 승인을 확인한다."""

import os

ADVERTISER_SCOPE = "advertiser-relationships:v1"


def require_server_approval(remote=None):
    if remote is None:
        from automation.collector.server_worker import Remote

        try:
            remote = Remote(
                os.getenv("RESEARCH_API_ORIGIN", ""), os.getenv("RESEARCH_API_TOKEN", "")
            )
        except ValueError:
            raise ValueError(
                "광고주 파생 사용 승인 확인을 위한 내부 API 설정이 필요합니다."
            ) from None
    try:
        state = remote.post("approval", {}).get("advertiser_derivation", {})
    except Exception:
        raise ValueError("광고주 파생 사용의 서버 승인 상태를 확인할 수 없습니다.") from None
    if state.get("approved") is not True or state.get("scope") != ADVERTISER_SCOPE:
        raise ValueError("YouTube 광고주 관계 추출·출력·공개 목적이 미승인 상태입니다.")
