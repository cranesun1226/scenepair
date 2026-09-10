from decimal import Decimal

RULE_VERSION = "traffic_rules_v1"


def build_insights(report, connection_status, measurement_status, target):
    period = report["period"]
    evidence = {"since": period["since"], "until": period["until"]}
    metrics = report["metrics"]
    coverage = report["coverage"]
    if connection_status == "reauth_required":
        return [
            _item(
                "reconnect_required",
                "Meta 접근 권한을 다시 확인해주세요",
                "최근 성과를 더 가져오려면 Meta 연결을 다시 확인해야 해요.",
                "Meta 재연결",
                "warning",
                evidence,
            )
        ]
    if coverage["missing_dates"] or report["freshness"]["stale"]:
        return [
            _item(
                "data_incomplete",
                "일부 성과 데이터의 갱신을 확인해주세요",
                "누락되거나 갱신이 지연된 날짜가 있어 전체 기간을 판단하지 않았어요.",
                "데이터 새로고침",
                "warning",
                evidence,
            )
        ]
    if period.get("includes_today"):
        return []
    if measurement_status != "verified" or coverage["internal_complete_days"] < 3:
        return [
            _item(
                "collecting_data",
                "판단에 필요한 데이터가 더 쌓이고 있어요",
                "측정 확인 후 집계가 끝난 날짜가 3일 이상 필요해요.",
                "집계 기준 확인",
                "info",
                evidence,
            )
        ]

    values = {key: value["value"] for key, value in metrics.items()}
    candidates = []
    clicks = values.get("meta_link_clicks")
    visits = values.get("tracked_visits")
    if clicks is not None and clicks >= 30 and visits == 0:
        candidates.append(
            _item(
                "tracking_check",
                "링크 클릭은 있지만 실험 링크 방문이 잡히지 않았어요",
                f"{clicks}회의 링크 클릭과 포투런 방문 0회를 확인했어요.",
                "실험 링크 점검하기",
                "warning",
                evidence,
            )
        )
    outbound = values.get("outbound_visits")
    cost = values.get("cost_per_outbound")
    if target and outbound is not None and outbound >= 20 and cost is not None:
        if Decimal(cost) > Decimal(target) * Decimal("1.2"):
            candidates.append(
                _item(
                    "goal_exceeded",
                    "제품 이동당 비용이 운영 목표보다 높아요",
                    f"이동당 {Decimal(cost).quantize(Decimal('1')):,.0f}원, 목표 {Decimal(target):,.0f}원이에요.",
                    "광고와 추천 흐름 점검하기",
                    "attention",
                    evidence,
                )
            )
    questionnaires = metrics["questionnaire_rate"]
    if visits is not None and visits >= 100 and questionnaires["value"] is not None:
        if Decimal(questionnaires["value"]) < 50:
            candidates.append(
                _item(
                    "question_drop",
                    "방문 후 질문 완료 전에 많이 이탈했어요",
                    f"방문 {visits}회 중 질문 완료 {questionnaires['numerator']}회예요.",
                    "질문 화면 점검하기",
                    "attention",
                    evidence,
                )
            )
    matches = metrics["match_rate"]
    if matches["denominator"] is not None and matches["denominator"] >= 50:
        if matches["value"] is not None and Decimal(matches["value"]) < 50:
            candidates.append(
                _item(
                    "match_drop",
                    "질문 완료 후 추천 도달이 낮아요",
                    "역할·니즈와 제품 타깃 설정을 확인해보세요.",
                    "제품 타깃 점검하기",
                    "attention",
                    evidence,
                )
            )
    outbound_rate = metrics["outbound_rate"]
    if outbound_rate["denominator"] is not None and outbound_rate["denominator"] >= 50:
        if outbound_rate["value"] is not None and Decimal(outbound_rate["value"]) < 20:
            candidates.append(
                _item(
                    "outbound_drop",
                    "추천 후 제품 이동이 낮아요",
                    "추천 카드의 핵심 가치와 이동 버튼을 확인해보세요.",
                    "추천 화면 점검하기",
                    "attention",
                    evidence,
                )
            )
    return candidates[:2]


def _item(rule_id, title, rationale, action, severity, evidence):
    return {
        "rule_id": rule_id,
        "rule_version": RULE_VERSION,
        "title": title,
        "rationale": rationale,
        "action": action,
        "severity": severity,
        "evidence": evidence,
    }
