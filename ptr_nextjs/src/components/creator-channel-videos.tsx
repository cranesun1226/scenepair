"use client";

import { useState } from "react";
import { number, timestamp, type Video } from "@/lib/creator-api";
import { EmptyState, SectionHeader } from "./ui";
import { channelEvent } from "@/lib/channel-analytics";

export function PublicVideos({ videos, hasMore, loadingMore, onLoadMore, onBack }: { videos: Video[]; hasMore: boolean; loadingMore: boolean; onLoadMore: () => void; onBack: () => void }) {
  const [query, setQuery] = useState("");
  const [sort, setSort] = useState("recent");
  const filtered = videos.filter(video => video.title.toLocaleLowerCase().includes(query.trim().toLocaleLowerCase()));
  const ordered = [...filtered].sort((a, b) => sort === "views" ? Number(b.view_count || 0) - Number(a.view_count || 0) : b.published_at.localeCompare(a.published_at));
  return <section className="report-section public-videos"><SectionHeader title="공개 영상 목록" description="최근 수집한 공개 영상 · 영상별 YouTube 누적 통계 · 최대 50개. 분석 기간과 별개입니다." actions={<button className="button quiet" type="button" onClick={onBack}>← 성과로 돌아가기</button>} />
    {videos.length ? <><div className="video-list-controls"><label>목록 내 제목 검색<input type="search" value={query} onChange={event => setQuery(event.target.value)} placeholder="수집한 영상에서 검색" /></label><label>정렬<select value={sort} onChange={event => setSort(event.target.value)}><option value="recent">최신순</option><option value="views">누적 조회수순</option></select></label></div>
      {ordered.length ? <div className="table-scroll" tabIndex={0} aria-label="최근 공개 영상 표"><table><thead><tr><th>영상</th><th>게시일</th><th>길이</th><th>영상 누적 조회수</th><th>좋아요</th><th>댓글</th></tr></thead><tbody>{ordered.map(video => <tr key={video.youtube_id}><td><a href={`https://www.youtube.com/watch?v=${encodeURIComponent(video.youtube_id)}`} target="_blank" rel="noreferrer" onClick={() => channelEvent("channel_video_opened", { source: "recent" })}>{video.title} ↗</a><small className="video-date">수집 {timestamp(video.collected_at)}</small></td><td>{video.published_at?.slice(0, 10)}</td><td>{video.duration?.replace("PT", "").replace("H", "시간 ").replace("M", "분 ").replace("S", "초")}</td><td>{number(video.view_count)}</td><td>{number(video.like_count)}</td><td>{number(video.comment_count)}</td></tr>)}</tbody></table></div> : <p className="report-note">검색어와 일치하는 영상이 없습니다.</p>}
      {hasMore ? <div className="form-actions"><button type="button" className="button quiet" disabled={loadingMore} onClick={onLoadMore}>{loadingMore ? "불러오는 중…" : "더 보기"}</button></div> : null}</> : <EmptyState title="확인된 공개 영상이 없습니다" description="공개 영상이 수집되면 이곳에 표시됩니다." />}
  </section>;
}
