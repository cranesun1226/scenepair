import uuid
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.utils import timezone

from growth.models import Visit
from meta_ads.models import (
    ExperimentMetaBinding,
    ExperimentVisitDaily,
    MetaCampaignDaily,
    MetaSyncCoverage,
)

from .insights import build_insights

FOUR_PLACES = Decimal("0.0001")


class ReportError(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


def parse_period(since_value, until_value):
    today = timezone.localdate()
    try:
        until = date.fromisoformat(until_value) if until_value else today - timedelta(days=1)
        since = date.fromisoformat(since_value) if since_value else until - timedelta(days=6)
    except ValueError as exc:
        raise ReportError("INVALID_DATE_RANGE") from exc
    days = (until - since).days + 1
    if days < 1 or days > 90 or until > today:
        raise ReportError("INVALID_DATE_RANGE")
    return since, until


def metric(value, source, availability="available", reason=None, numerator=None, denominator=None):
    result = {
        "value": value,
        "source": source,
        "availability": availability,
        "reason": reason,
    }
    if numerator is not None or denominator is not None:
        result.update({"numerator": numerator, "denominator": denominator})
    return result


def ratio(numerator, denominator, source, availability="available", reason=None):
    if denominator == 0:
        return metric(None, source, availability, reason or "zero_denominator", numerator, denominator)
    value = (Decimal(numerator) * 100 / Decimal(denominator)).quantize(
        FOUR_PLACES, rounding=ROUND_HALF_UP
    )
    return metric(str(value), source, availability, reason, numerator, denominator)


def money_ratio(numerator, denominator, source, availability="available", reason=None):
    if denominator == 0:
        return metric(None, source, availability, reason or "zero_denominator", str(numerator), denominator)
    value = (Decimal(numerator) / Decimal(denominator)).quantize(
        FOUR_PLACES, rounding=ROUND_HALF_UP
    )
    return metric(str(value), source, availability, reason, str(numerator), denominator)


def unavailable_metrics(reason):
    sources = {
        "meta_spend": "meta",
        "meta_impressions": "meta",
        "meta_link_clicks": "meta",
        "meta_link_ctr": "meta",
        "meta_link_cpc": "meta",
        "meta_cpm": "meta",
        "tracked_visits": "porturun_meta_link",
        "questionnaire_rate": "porturun_meta_link",
        "match_rate": "porturun_meta_link",
        "outbound_rate": "porturun_meta_link",
        "outbound_visits": "porturun_meta_link",
        "cost_per_outbound": "combined",
    }
    return {key: metric(None, source, "unavailable", reason) for key, source in sources.items()}


def build_report(experiment, since, until, include_comparison=True, include_insights=True):
    dates = [since + timedelta(days=offset) for offset in range((until - since).days + 1)]
    binding = (
        ExperimentMetaBinding.objects.select_related("campaign__ad_account__connection")
        .filter(experiment=experiment)
        .first()
    )
    period = {
        "since": since.isoformat(),
        "until": until.isoformat(),
        "timezone": "Asia/Seoul",
        "currency": "KRW",
        "includes_today": until == timezone.localdate(),
    }
    if not binding:
        report = _base_report(experiment, period, dates, None)
        report["metrics"] = unavailable_metrics("not_connected")
        return report

    campaign = binding.campaign
    connection = campaign.ad_account.connection
    daily = {
        row.date: row
        for row in MetaCampaignDaily.objects.filter(
            campaign=campaign,
            definition_version=MetaCampaignDaily.DEFINITION_VERSION,
            date__range=(since, until),
        )
    }
    coverage_dates = set(
        MetaSyncCoverage.objects.filter(
            campaign=campaign,
            definition_version=MetaCampaignDaily.DEFINITION_VERSION,
            date__range=(since, until),
        ).values_list("date", flat=True)
    )
    internal = {
        row.date: row
        for row in ExperimentVisitDaily.objects.filter(
            experiment=experiment,
            traffic_source=Visit.TrafficSource.META_LINK,
            date__range=(since, until),
        )
    }
    missing_meta = [value for value in dates if value not in coverage_dates]
    comparable_dates = [
        value for value in dates if not binding.comparable_from or value >= binding.comparable_from
    ]
    missing_internal = [value for value in comparable_dates if value not in internal]
    provisional = [value for value in comparable_dates if value in internal and not internal[value].is_final]
    missing = sorted(set(missing_meta + missing_internal))
    meta_available = not missing_meta
    internal_available = not missing_internal and bool(comparable_dates)
    internal_state = "provisional" if provisional else "available"
    internal_reason = "cohort_open" if provisional else None

    if meta_available:
        spend = sum((daily[value].spend for value in dates), Decimal("0"))
        impressions = sum(daily[value].impressions for value in dates)
        click_values = [daily[value].link_clicks for value in dates]
        clicks_available = all(value is not None for value in click_values)
        clicks = sum(click_values) if clicks_available else None
        metrics = {
            "meta_spend": metric(f"{spend:.2f}", "meta"),
            "meta_impressions": metric(impressions, "meta"),
            "meta_link_clicks": metric(
                clicks,
                "meta",
                "available" if clicks_available else "unavailable",
                None if clicks_available else "field_unavailable",
            ),
            "meta_link_ctr": (
                ratio(clicks, impressions, "meta")
                if clicks_available
                else metric(None, "meta", "unavailable", "field_unavailable")
            ),
            "meta_link_cpc": (
                money_ratio(spend, clicks, "meta")
                if clicks_available
                else metric(None, "meta", "unavailable", "field_unavailable")
            ),
            "meta_cpm": money_ratio(spend * 1000, impressions, "meta"),
        }
    else:
        metrics = {
            key: metric(None, "meta", "unavailable", "incomplete_coverage")
            for key in (
                "meta_spend",
                "meta_impressions",
                "meta_link_clicks",
                "meta_link_ctr",
                "meta_link_cpc",
                "meta_cpm",
            )
        }
        spend = None

    if internal_available:
        visits = sum(internal[value].visits for value in comparable_dates)
        questionnaires = sum(internal[value].questionnaires for value in comparable_dates)
        matches = sum(internal[value].matches for value in comparable_dates)
        outbound = sum(internal[value].outbound_visits for value in comparable_dates)
        metrics.update(
            {
                "tracked_visits": metric(
                    visits, "porturun_meta_link", internal_state, internal_reason
                ),
                "questionnaire_rate": ratio(
                    questionnaires,
                    visits,
                    "porturun_meta_link",
                    internal_state,
                    internal_reason,
                ),
                "match_rate": ratio(
                    matches,
                    questionnaires,
                    "porturun_meta_link",
                    internal_state,
                    internal_reason,
                ),
                "outbound_rate": ratio(
                    outbound,
                    matches,
                    "porturun_meta_link",
                    internal_state,
                    internal_reason,
                ),
                "outbound_visits": metric(
                    outbound, "porturun_meta_link", internal_state, internal_reason
                ),
            }
        )
    else:
        visits = questionnaires = matches = outbound = None
        metrics.update(
            {
                key: metric(None, "porturun_meta_link", "unavailable", "incomplete_coverage")
                for key in (
                    "tracked_visits",
                    "questionnaire_rate",
                    "match_rate",
                    "outbound_rate",
                    "outbound_visits",
                )
            }
        )

    combined_available = (
        meta_available
        and internal_available
        and binding.measurement_status == ExperimentMetaBinding.MeasurementStatus.VERIFIED
        and (not binding.comparable_from or since >= binding.comparable_from)
    )
    if combined_available:
        metrics["cost_per_outbound"] = money_ratio(
            spend, outbound, "combined", internal_state, internal_reason
        )
    else:
        reason = (
            "measurement_not_verified"
            if binding.measurement_status != ExperimentMetaBinding.MeasurementStatus.VERIFIED
            else "before_measurement_start"
            if binding.comparable_from and since < binding.comparable_from
            else "incomplete_coverage"
        )
        metrics["cost_per_outbound"] = metric(None, "combined", "unavailable", reason)

    report = _base_report(experiment, period, dates, binding)
    report["coverage"] = {
        "meta_complete_days": len(coverage_dates),
        "requested_days": len(dates),
        "internal_complete_days": sum(
            1 for value in comparable_dates if value in internal and internal[value].is_final
        ),
        "missing_dates": [value.isoformat() for value in missing],
        "provisional_dates": [value.isoformat() for value in provisional],
    }
    report["metrics"] = metrics
    report["series"] = [
        {
            "date": value.isoformat(),
            "meta_spend": f"{daily[value].spend:.2f}" if value in daily else None,
            "meta_link_clicks": daily[value].link_clicks if value in daily else None,
            "tracked_visits": internal[value].visits if value in internal else None,
            "questionnaires": internal[value].questionnaires if value in internal else None,
            "matches": internal[value].matches if value in internal else None,
            "outbound_visits": internal[value].outbound_visits if value in internal else None,
            "availability_by_source": {
                "meta": "available" if value in coverage_dates else "unavailable",
                "porturun": (
                    "provisional"
                    if value in internal and not internal[value].is_final
                    else "available"
                    if value in internal
                    else "unavailable"
                ),
            },
        }
        for value in dates
    ]
    if include_insights and not period["includes_today"]:
        stable_dates = list(dates)
        while stable_dates and stable_dates[-1] in provisional:
            stable_dates.pop()
        insight_report = report
        if stable_dates and stable_dates[-1] != until:
            insight_report = build_report(
                experiment,
                stable_dates[0],
                stable_dates[-1],
                include_comparison=False,
                include_insights=False,
            )
        report["insights"] = build_insights(
            insight_report,
            connection.status,
            binding.measurement_status,
            experiment.target_cost_per_outbound,
        )
    if include_comparison and not period["includes_today"]:
        days = len(dates)
        previous_until = since - timedelta(days=1)
        previous_since = previous_until - timedelta(days=days - 1)
        previous = build_report(
            experiment,
            previous_since,
            previous_until,
            include_comparison=False,
            include_insights=False,
        )
        has_provisional = bool(
            report["coverage"]["provisional_dates"]
            or previous["coverage"]["provisional_dates"]
        )
        available = (
            not previous["coverage"]["missing_dates"]
            and not missing
            and not has_provisional
        )
        report["comparison"] = {
            "since": previous_since.isoformat(),
            "until": previous_until.isoformat(),
            "available": available,
            "reason": (
                None
                if available
                else "provisional_data"
                if has_provisional
                else "incomplete_coverage"
            ),
            "metrics": previous["metrics"] if available else {},
        }
    return report


def _base_report(experiment, period, dates, binding):
    last_success = binding.campaign.ad_account.last_success_at if binding else None
    stale = not last_success or last_success < timezone.now() - timedelta(hours=6)
    return {
        "experiment_id": experiment.id,
        "experiment_name": experiment.name,
        "product_id": str(experiment.product_id),
        "product_name": experiment.product.name,
        "experiment_status": experiment.status,
        "meta_status": (
            binding.campaign.effective_status if binding else "not_connected"
        ),
        "measurement_status": binding.measurement_status if binding else "not_connected",
        "measurement_since": (
            binding.comparable_from.isoformat()
            if binding and binding.comparable_from
            else None
        ),
        "report_revision": str(uuid.uuid4()),
        "period": period,
        "comparison": {"available": False, "reason": "not_requested"},
        "freshness": {
            "last_success_at": last_success.isoformat() if last_success else None,
            "stale": stale,
        },
        "coverage": {
            "meta_complete_days": 0,
            "requested_days": len(dates),
            "internal_complete_days": 0,
            "missing_dates": [value.isoformat() for value in dates],
            "provisional_dates": [],
        },
        "series": [],
        "insights": [],
        "public_summary": experiment.public_summary,
        "manual_reference": {
            "spend": str(experiment.spend),
            "reported_conversions": experiment.reported_conversions,
            "report_as_of": experiment.report_as_of.isoformat()
            if experiment.report_as_of
            else None,
            "conversion_definition": experiment.conversion_definition,
        },
    }
