"use client";

import { useState } from "react";
import { number, type Report, type Row, type Video } from "@/lib/creator-api";
import { contentTypeLabel, trafficSourceLabel } from "@/lib/creator-labels";
import { DailyChart, ReportNote, ReportTable } from "./creator-reports";
import { InfoTip, SectionHeader } from "./ui";
import { channelEvent } from "@/lib/channel-analytics";

export function formatWatchMinutes(value: Row[string] | undefined) {
  if (value == null) return "—";
  const minutes = Number(value);
  if (!Number.isFinite(minutes)) return "—";
  if (minutes === 0) return "0분";
  if (minutes > 0 && minutes < 1) return "1분 미만";
  if (minutes < 60) return `${number(minutes, 1)}분`;
  const hours = Math.floor(minutes / 60);
  const rest = Math.floor(minutes % 60);
  return rest ? `${number(hours)}시간 ${rest}분` : `${number(hours)}시간`;
}

export function formatDuration(value: Row[string] | undefined) {
  if (value == null) return "—";
  const seconds = Number(value);
  if (!Number.isFinite(seconds)) return "—";
  const whole = Math.round(seconds);
  return whole >= 60 ? `${Math.floor(whole / 60)}분 ${whole % 60}초` : `${whole}초`;
}

function comparisonValue(row: Row, key: string): number | null {
  if (key === "subscribersNet") return row.subscribersGained == null || row.subscribersLost == null ? null : Number(row.subscribersGained) - Number(row.subscribersLost);
  return row[key] == null ? null : Number(row[key]);
}

function comparisonLabel(current: Row | undefined, previous: Row | undefined, key: string, formatter: (value: number) => string) {
  if (!current || !previous) return null;
  const now = comparisonValue(current, key);
  const before = comparisonValue(previous, key);
  if (now === null || before === null || !Number.isFinite(now) || !Number.isFinite(before)) return null;
  const delta = now - before;
  const sign = delta > 0 ? "+" : delta < 0 ? "−" : "±";
  const percent = before > 0 ? ` (${number(Math.abs(delta / before * 100), 1)}%)` : "";
  return `전기 대비 ${sign}${formatter(Math.abs(delta))}${percent}`;
}

export function PerformanceReports({ reports, period, videos, onOpenVideos }: { reports: Record<string, Report>; period: number; videos: Video[]; onOpenVideos: () => void }) {
  const summary = reports.summary?.rows[0];
  const gained = summary?.subscribersGained;
  const lost = summary?.subscribersLost;
  const net = gained == null || lost == null ? null : Number(gained) - Number(lost);
  const [showTen, setShowTen] = useState(false);
  const topRows = reports.top_videos?.rows || [];
  const previous = reports.summary?.comparison?.row;
  const metrics = [
    { title: "조회수", value: number(summary?.views), unit: "회", comparison: comparisonLabel(summary, previous, "views", value => `${number(value)}회`) },
    { title: "총 시청시간", value: formatWatchMinutes(summary?.estimatedMinutesWatched), unit: "", comparison: comparisonLabel(summary, previous, "estimatedMinutesWatched", value => formatWatchMinutes(value)) },
    { title: "평균 시청시간", value: formatDuration(summary?.averageViewDuration), unit: "", comparison: comparisonLabel(summary, previous, "averageViewDuration", value => formatDuration(value)) },
    { title: "순증 구독자", value: number(net), unit: "명", comparison: comparisonLabel(summary, previous, "subscribersNet", value => `${number(value)}명`) },
  ];
  return <>
    {reports.summary?.comparison ? <p className="report-note comparison-period">직전 동기간 {reports.summary.comparison.start}–{reports.summary.comparison.end} 비교</p> : null}
    <div className="metric-grid">{metrics.map(item => <div className="metric" key={item.title}><span>{item.title}</span><strong>{item.value}<small>{item.unit}</small></strong>{item.comparison ? <span className="metric-comparison">{item.comparison}</span> : null}</div>)}</div>
    <ReportNote report={reports.summary} />
    <DailyChart report={reports.daily} />
    <section className="report-section"><SectionHeader title={`이 기간 상위 영상`} description={`선택한 ${period}일 조회수 순 · 최대 10개`} actions={<button className="button quiet" type="button" onClick={onOpenVideos}>공개 영상 목록</button>} /><ReportNote report={reports.top_videos} />
      {topRows.length ? <><div className="table-scroll" tabIndex={0} aria-label="선택 기간 상위 영상 표"><table><thead><tr><th>영상</th><th>기간 조회수</th><th>평균 시청시간</th></tr></thead><tbody>{topRows.slice(0, showTen ? 10 : 5).map((row, index) => {
        const id = String(row.video || "");
        const video = videos.find(item => item.youtube_id === id);
        const title = video?.title || row.title || "정보를 확인할 수 없는 영상";
        const published = video?.published_at || row.published_at;
        return <tr key={`${id}-${index}`}><td><a href={`https://www.youtube.com/watch?v=${encodeURIComponent(id)}`} target="_blank" rel="noreferrer" onClick={() => channelEvent("channel_video_opened", { source: "top" })}>{title} ↗</a>{published ? <small className="video-date">게시 {String(published).slice(0, 10)}</small> : null}</td><td>{number(row.views)}회</td><td>{formatDuration(row.averageViewDuration)}</td></tr>;
      })}</tbody></table></div>{topRows.length > 5 && !showTen ? <button className="button quiet" type="button" onClick={() => setShowTen(true)}>상위 10개 보기</button> : null}</> : <p className="report-note">선택 기간에 제공된 상위 영상 데이터가 없습니다.</p>}
    </section>
    <ReportTable title="콘텐츠 유형별 성과" report={reports.content} columns={[{ key: "creatorContentType", title: "콘텐츠", format: contentTypeLabel }, { key: "views", title: "조회수", format: v => number(v) }, { key: "engagedViews", title: "유효 조회수", format: v => number(v) }]} />
    <ReportTable title="유입 경로별 조회수" report={reports.traffic} columns={[{ key: "insightTrafficSourceType", title: "유입 경로", format: trafficSourceLabel }, { key: "views", title: "조회수", format: v => number(v) }]} />
    <details className="performance-details"><summary>상세 지표와 반응 보기</summary><dl className="secondary-metrics">{[
      ["유효 조회수", "engagedViews", "회"], ["평균 시청 비율", "averageViewPercentage", "%"], ["늘어난 구독자", "subscribersGained", "명"], ["줄어든 구독자", "subscribersLost", "명"], ["좋아요", "likes", "개"], ["댓글", "comments", "개"], ["공유", "shares", "회"],
    ].map(([title, key, unit]) => <div key={key}><dt>{title}{key === "engagedViews" ? <> <InfoTip label="유효 조회수 안내">첫 프레임을 넘어 시청했거나 클릭·탭해 재생된 횟수입니다. 고유 시청자 수가 아닙니다.</InfoTip></> : null}</dt><dd>{number(summary?.[key], 1)} {unit}</dd></div>)}</dl></details>
  </>;
}
