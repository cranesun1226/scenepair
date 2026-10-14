import type { Report } from "@/lib/creator-api";
import { dateLabel } from "@/lib/creator-api";
import { Placeholder } from "./loading-state";

export const CHANNEL_PERIODS = [
  { value: 28 as const, label: "28일" },
  { value: 90 as const, label: "90일" },
  { value: 365 as const, label: "1년" },
];
export const CHART_METRICS = [
  { value: "views", label: "조회수", unit: "회" },
  { value: "estimatedMinutesWatched", label: "시청시간", unit: "분" },
  { value: "engagedViews", label: "유효 조회수", unit: "회" },
  { value: "subscribersNet", label: "순증 구독자", unit: "명" },
];

export function ChannelSyncStatus({
  report,
  pending = false,
  syncing = false,
}: {
  report?: Report;
  pending?: boolean;
  syncing?: boolean;
}) {
  return (
    <div className="sync-line">
      <div className="sync-line-meta" role="status">
        {syncing ? <span>갱신 중</span> : null}
        <span className="channel-sync-value">
          {pending ? (
            <Placeholder className="skeleton-short" />
          ) : report ? (
            `${dateLabel(report.collected_at)} 갱신`
          ) : (
            "첫 수집 대기 중"
          )}
        </span>
      </div>
    </div>
  );
}

export function ChannelPeriodSummary({
  report,
  loading = false,
  audience = false,
}: {
  report?: Report;
  loading?: boolean;
  audience?: boolean;
}) {
  const start = audience ? report?.requested_start : report?.actual_start;
  const end = audience ? report?.requested_end : report?.actual_end;
  const partial =
    !audience &&
    start &&
    end &&
    (start !== report?.requested_start || end !== report?.requested_end);
  return (
    <div
      className="comparison-period"
      role="note"
      aria-label={audience ? "시청자 집계 기간" : "성과 집계와 비교 기간"}
    >
      <p className="channel-period-primary">
        <span>{audience ? "집계 기간" : "집계"}</span>{" "}
        <span className="channel-period-value">
          {loading ? <Placeholder /> : start && end ? `${start} ~ ${end}` : "첫 동기화 대기"}
        </span>{" "}
      </p>
      <details className="channel-period-details">
        <summary>집계 안내</summary>
        <div>
          <p>날짜는 YouTube 집계 기준인 미국 태평양 시간을 따릅니다.</p>
          {audience ? <p>제공된 집계 비율이며 일부 항목은 제한될 수 있습니다.</p> : null}
          {!audience && report?.comparison ? (
            <p>
              비교 {report.comparison.start} ~ {report.comparison.end} · 같은 일수의 이전 기간
            </p>
          ) : null}
          {partial ? (
            <p>
              선택 기간 {report?.requested_start} ~ {report?.requested_end} 중 데이터가 제공된
              날짜만 집계했습니다.
            </p>
          ) : null}
        </div>
      </details>
    </div>
  );
}
