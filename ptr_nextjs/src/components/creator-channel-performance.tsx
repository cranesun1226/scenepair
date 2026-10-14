"use client";

import { number, type Report, type Video } from "@/lib/creator-api";
import { contentTypeLabel, trafficSourceLabel } from "@/lib/creator-labels";
import { DailyChart, ReportNote, ReportTable } from "./creator-reports";
import { ReportDisclosure } from "./report-disclosure";
import { VideoThumbnail } from "./creator-channel-videos";
import { SectionHeader } from "./ui";
import { ChannelPeriodSummary } from "./channel-report-ui";
import { ChannelMetrics, formatDuration } from "./channel-summary-metrics";
export { formatDuration } from "./channel-summary-metrics";
import { channelEvent } from "@/lib/channel-analytics";

export function PerformanceReports({
  reports,
  videos,
  onOpenVideos,
}: {
  reports: Record<string, Report>;
  videos: Video[];
  onOpenVideos: () => void;
}) {
  const summary = reports.summary?.rows[0];
  const topRows = reports.top_videos?.rows || [];
  return (
    <>
      <ChannelPeriodSummary report={reports.summary} />
      <ChannelMetrics report={reports.summary} />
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
            note="영상 유형별 조회수와 유효 조회수"
            report={reports.content}
            columns={[
              { key: "creatorContentType", title: "콘텐츠", format: contentTypeLabel },
              { key: "views", title: "조회수", format: (v) => number(v) },
              { key: "engagedViews", title: "유효 조회수", format: (v) => number(v) },
            ]}
          />
          <ReportTable
            title="유입 경로별 조회수"
            note="시청자가 영상을 발견한 경로"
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
