"use client";

import {
  formatTotalWatchMinutes,
  formatWatchMinutes,
  number,
  type Report,
  type Row,
  type Video,
} from "@/lib/creator-api";
import { contentTypeLabel, trafficSourceLabel } from "@/lib/creator-labels";
import { DailyChart, ReportNote, ReportTable } from "./creator-reports";
import { ReportDisclosure } from "./report-disclosure";
import { VideoThumbnail } from "./creator-channel-videos";
import { SectionHeader } from "./ui";
import { channelEvent } from "@/lib/channel-analytics";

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

export function PerformanceReports({
  reports,
  videos,
  onOpenVideos,
}: {
  reports: Record<string, Report>;
  videos: Video[];
  onOpenVideos: () => void;
}) {
  const summaryReport = reports.summary;
  const summary = summaryReport?.rows[0];
  const actualStart = summaryReport?.actual_start;
  const actualEnd = summaryReport?.actual_end;
  const partialPeriod =
    actualStart &&
    actualEnd &&
    (actualStart !== summaryReport.requested_start || actualEnd !== summaryReport.requested_end);
  const gained = summary?.subscribersGained;
  const lost = summary?.subscribersLost;
  const net = gained == null || lost == null ? null : Number(gained) - Number(lost);
  const topRows = reports.top_videos?.rows || [];
  const previous = reports.summary?.comparison?.row;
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
    <>
      {actualStart && actualEnd ? (
        <div className="comparison-period" role="note" aria-label="성과 집계와 비교 기간">
          <p>
            집계 {actualStart} ~ {actualEnd} · 미국 태평양 시간
          </p>
          {summaryReport.comparison ? (
            <p>
              비교 {summaryReport.comparison.start} ~ {summaryReport.comparison.end} · 같은 일수의
              이전 기간
            </p>
          ) : null}
          {partialPeriod ? (
            <p>
              선택 기간 {summaryReport.requested_start} ~ {summaryReport.requested_end} 중 데이터가
              제공된 날짜만 집계했습니다.
            </p>
          ) : null}
        </div>
      ) : null}
      <div className="metric-grid">
        {metrics.map((item) => (
          <div className="metric" key={item.title}>
            <span>{item.title}</span>
            <strong>
              {item.value}
              <small>{item.unit}</small>
            </strong>
            {item.comparison ? <span className="metric-comparison">{item.comparison}</span> : null}
            {"detail" in item && item.detail ? (
              <span className="metric-detail">{item.detail}</span>
            ) : null}
          </div>
        ))}
      </div>
      <ReportNote report={reports.summary} />
      <div className="performance-main-grid">
        <DailyChart report={reports.daily} />
        <section className="report-section top-videos-section">
          <SectionHeader
            title="이 기간 상위 영상"
            description="조회수 상위 5개"
            actions={
              <button className="button quiet" type="button" onClick={onOpenVideos}>
                공개 영상 목록
              </button>
            }
          />
          <ReportNote report={reports.top_videos} />
          {topRows.length ? (
            <ol className="top-videos-list">
              {topRows.slice(0, 5).map((row, index) => {
                const id = String(row.video || "");
                const video = videos.find((item) => item.youtube_id === id);
                const title = video?.title || row.title || "정보를 확인할 수 없는 영상";
                return (
                  <li key={`${id}-${index}`}>
                    <VideoThumbnail src={video?.thumbnail} />
                    <div>
                      <a
                        href={`https://www.youtube.com/watch?v=${encodeURIComponent(id)}`}
                        target="_blank"
                        rel="noreferrer"
                        onClick={() => channelEvent("channel_video_opened", { source: "top" })}
                      >
                        {title} ↗
                      </a>
                      <span className="top-video-meta">
                        기간 조회수 <strong>{number(row.views)}회</strong> · 평균 시청{" "}
                        {formatDuration(row.averageViewDuration)}
                      </span>
                    </div>
                  </li>
                );
              })}
            </ol>
          ) : (
            <p className="report-note">선택 기간에 제공된 상위 영상 데이터가 없습니다.</p>
          )}
        </section>
      </div>
      <ReportDisclosure title="시청과 반응">
        <section className="report-section response-section">
          <SectionHeader
            title="시청과 반응"
            description="유효 조회수: 첫 프레임을 넘겨 시청했거나 직접 재생한 횟수"
          />
          <dl className="secondary-metrics">
            {[
              ["유효 조회수", "engagedViews", "회"],
              ["평균 시청 비율", "averageViewPercentage", "%"],
              ["좋아요", "likes", "개"],
              ["댓글", "comments", "개"],
              ["공유", "shares", "회"],
            ].map(([title, key, unit]) => (
              <div key={key}>
                <dt>{title}</dt>
                <dd>
                  {number(summary?.[key], 1)} {unit}
                </dd>
              </div>
            ))}
          </dl>
        </section>
      </ReportDisclosure>
      <ReportDisclosure title="콘텐츠 유형·유입 경로">
        <div className="performance-breakdown-grid">
          <ReportTable
            title="콘텐츠 유형별 성과"
            report={reports.content}
            columns={[
              { key: "creatorContentType", title: "콘텐츠", format: contentTypeLabel },
              { key: "views", title: "조회수", format: (v) => number(v) },
              { key: "engagedViews", title: "유효 조회수", format: (v) => number(v) },
            ]}
          />
          <ReportTable
            title="유입 경로별 조회수"
            report={reports.traffic}
            columns={[
              { key: "insightTrafficSourceType", title: "유입 경로", format: trafficSourceLabel },
              { key: "views", title: "조회수", format: (v) => number(v) },
            ]}
          />
        </div>
      </ReportDisclosure>
    </>
  );
}
