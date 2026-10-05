"use client";
import { useEffect, useState } from "react";
import { number, timestamp } from "@/lib/creator-api";
import { ageGroupLabel, genderLabel, countryLabel } from "@/lib/creator-labels";
import { ChannelDetailLoading } from "./console-loading";
import { matchingApi, type CreatorChannel } from "@/lib/matching-api";
export function ChannelDetail({
  channelId,
  ages,
  gender,
  analytics,
  pplType,
}: {
  channelId: string;
  ages: string[];
  gender: string;
  analytics: boolean;
  pplType?: string | null;
}) {
  const [channel, setChannel] = useState<
    | (CreatorChannel & {
        type_audience_at?: string;
        type_audience?: { ageGroup: string; gender: string; viewerPercentage: number }[];
      })
    | null
  >(null);
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  const params = new URLSearchParams();
  for (const age of ages) params.append("age", age);
  if (gender !== "all") params.set("gender", gender);
  if (pplType) params.set("ppl_type", pplType);
  const query = params.toString();
  useEffect(() => {
    const controller = new AbortController();
    setChannel(null);
    setError("");
    void matchingApi<{ creator: CreatorChannel }>(
      `business/creators/${channelId}/?${query}`,
      undefined,
      undefined,
      controller.signal,
    )
      .then((result) => {
        if (!controller.signal.aborted) setChannel(result.creator);
      })
      .catch((e) => {
        if (!controller.signal.aborted) setError(e.message);
      });
    return () => controller.abort();
  }, [channelId, query, retry]);
  if (error)
    return (
      <p role="alert">
        {error}{" "}
        <button className="inline-action" onClick={() => setRetry((v) => v + 1)}>
          다시 불러오기
        </button>
      </p>
    );
  if (!channel) return <ChannelDetailLoading />;
  const reports = channel.reports || {};
  const matrix = [...(channel.type_audience || reports.demographics_90?.rows || [])].sort(
    (a, b) =>
      String(a.ageGroup).localeCompare(String(b.ageGroup)) ||
      String(a.gender).localeCompare(String(b.gender)),
  );
  return (
    <div className="discovery-channel-detail">
      <p className="small-muted">
        공개 영상 {number(channel.video_count)}개
        {channel.avg_views_at ? ` · 평균 조회수 갱신 ${timestamp(channel.avg_views_at)}` : ""}
      </p>
      {analytics && (Object.keys(reports).length || matrix.length) ? (
        <>
          <section>
            <h4>최근 성과</h4>
            <div className="discovery-report-summary">
              {([28, 90] as const).map((period) => {
                const report = reports[`summary_${period}`];
                return report ? (
                  <p key={period}>
                    최근 {period}일{" "}
                    <strong>
                      {report.rows[0]?.views == null
                        ? "미제공"
                        : `${number(report.rows[0].views)}회 조회`}
                    </strong>
                  </p>
                ) : null;
              })}
            </div>
          </section>
          {matrix.length ? (
            <section>
              <h4>
                {channel.type_audience
                  ? `${pplType === "SHORTS" ? "쇼츠" : "일반 영상"} 표본 · `
                  : "채널 전체 · "}
                연령·성별 · 90일
              </h4>
              <p className="small-muted">
                로그인 시청자 비율 · 수집{" "}
                {timestamp(channel.type_audience_at || reports.demographics_90?.collected_at)}
              </p>
              <div className="discovery-demographics">
                {matrix.map((row, i) => (
                  <span key={i}>
                    {ageGroupLabel(String(row.ageGroup))} {genderLabel(String(row.gender))}{" "}
                    <strong>{number(row.viewerPercentage, 1)}%</strong>
                  </span>
                ))}
              </div>
            </section>
          ) : null}
          {reports.countries_90?.rows.length ? (
            <section>
              <h4>국가별 조회 · 90일</h4>
              <div className="discovery-demographics">
                {reports.countries_90.rows.slice(0, 8).map((row, i) => (
                  <span key={i}>
                    {countryLabel(String(row.country))} <strong>{number(row.views)}회</strong>
                  </span>
                ))}
              </div>
            </section>
          ) : null}
        </>
      ) : (
        <p className="small-muted">추가 시청자 통계는 현재 제공되지 않습니다.</p>
      )}
      <section>
        <h4>최근 공개 영상</h4>
        {channel.videos?.length ? (
          <ul className="discovery-videos">
            {channel.videos.map((video) => (
              <li key={video.youtube_id}>
                <a
                  href={`https://www.youtube.com/watch?v=${encodeURIComponent(video.youtube_id)}`}
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  {video.title} ↗
                </a>
                <span>
                  {video.view_count == null ? "조회수 미제공" : `${number(video.view_count)}회`}
                </span>
              </li>
            ))}
          </ul>
        ) : (
          <p className="small-muted">아직 공개 영상 정보가 없습니다.</p>
        )}
      </section>
    </div>
  );
}
