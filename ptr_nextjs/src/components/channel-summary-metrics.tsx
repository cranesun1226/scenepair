"use client";

import {
  formatTotalWatchMinutes,
  formatWatchMinutes,
  number,
  type Report,
  type Row,
} from "@/lib/creator-api";

export function formatDuration(value: Row[string] | undefined) {
  if (value == null) return "—";
  const seconds = Number(value);
  if (!Number.isFinite(seconds)) return "—";
  const whole = Math.round(seconds);
  return whole >= 60 ? `${Math.floor(whole / 60)}분 ${whole % 60}초` : `${whole}초`;
}

function comparisonValue(row: Row, key: string): number | null {
  if (key === "subscribersNet")
    return row.subscribersGained == null || row.subscribersLost == null
      ? null
      : Number(row.subscribersGained) - Number(row.subscribersLost);
  return row[key] == null ? null : Number(row[key]);
}

function comparisonLabel(
  current: Row | undefined,
  previous: Row | undefined,
  key: string,
  formatter: (value: number) => string,
) {
  if (!current || !previous) return null;
  const now = comparisonValue(current, key);
  const before = comparisonValue(previous, key);
  if (now === null || before === null || !Number.isFinite(now) || !Number.isFinite(before))
    return null;
  const delta = now - before;
  const sign = delta > 0 ? "+" : delta < 0 ? "−" : "±";
  const percent = before > 0 ? ` (${number(Math.abs((delta / before) * 100), 1)}%)` : "";
  return `전기 대비 ${sign}${formatter(Math.abs(delta))}${percent}`;
}

export function ChannelMetrics({ report: summaryReport }: { report?: Report }) {
  const summary = summaryReport?.rows[0];
  const gained = summary?.subscribersGained;
  const lost = summary?.subscribersLost;
  const net = gained == null || lost == null ? null : Number(gained) - Number(lost);
  const previous = summaryReport?.comparison?.row;
  const metrics = [
    {
      title: "조회수",
      value: number(summary?.views),
      unit: "회",
      comparison: comparisonLabel(summary, previous, "views", (value) => `${number(value)}회`),
    },
    {
      title: "총 시청시간",
      value: formatTotalWatchMinutes(
        summary?.estimatedMinutesWatched,
        summary?.views,
        summary?.averageViewDuration,
      ),
      unit: "",
      comparison: comparisonLabel(summary, previous, "estimatedMinutesWatched", (value) =>
        formatWatchMinutes(value),
      ),
    },
    {
      title: "평균 시청시간",
      value: formatDuration(summary?.averageViewDuration),
      unit: "",
      comparison: comparisonLabel(summary, previous, "averageViewDuration", (value) =>
        formatDuration(value),
      ),
    },
    {
      title: "순증 구독자",
      value: number(net),
      unit: "명",
      comparison: comparisonLabel(
        summary,
        previous,
        "subscribersNet",
        (value) => `${number(value)}명`,
      ),
      detail:
        gained == null || lost == null ? null : `증가 ${number(gained)}명 · 감소 ${number(lost)}명`,
    },
  ];
  return (
    <div className="metric-grid">
      {metrics.map((item) => (
        <div className="metric" key={item.title}>
          {"detail" in item && item.detail ? (
            <details className="metric-info">
              <summary>
                {item.title} <span aria-hidden="true">ⓘ</span>
              </summary>
              <p>{item.detail}</p>
            </details>
          ) : (
            <span>{item.title}</span>
          )}
          <strong>
            {item.value}
            <small>{item.unit}</small>
          </strong>
          <span className="metric-comparison">{item.comparison || " "}</span>
        </div>
      ))}
    </div>
  );
}
