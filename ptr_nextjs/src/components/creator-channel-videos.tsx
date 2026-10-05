"use client";

import { useState } from "react";
import { number, type Video } from "@/lib/creator-api";
import { EmptyState, SectionHeader } from "./ui";
import { VideoPlaceholderRows } from "./console-loading";
import { VideoListScope } from "./video-list-scope";
import { channelEvent } from "@/lib/channel-analytics";

export function VideoThumbnail({ src }: { src?: string }) {
  const [failed, setFailed] = useState(false);
  return (
    <span className="video-thumbnail" aria-hidden="true">
      {src && !failed ? (
        <img src={src} alt="" loading="lazy" decoding="async" onError={() => setFailed(true)} />
      ) : (
        <span>▶</span>
      )}
    </span>
  );
}
export function PublicVideos({
  videos,
  collectedAt,
  hasMore,
  loadingMore,
  loading = false,
  onLoadMore,
  onBack,
}: {
  loading?: boolean;
  videos: Video[];
  collectedAt?: string | null;
  hasMore: boolean;
  loadingMore: boolean;
  onLoadMore: () => void;
  onBack: () => void;
}) {
  const [query, setQuery] = useState("");
  const [sort, setSort] = useState("recent");
  const filtered = videos.filter((video) =>
    video.title.toLocaleLowerCase().includes(query.trim().toLocaleLowerCase()),
  );
  const ordered = [...filtered].sort((a, b) =>
    sort === "views"
      ? Number(b.view_count || 0) - Number(a.view_count || 0)
      : b.published_at.localeCompare(a.published_at),
  );
  const duration = (video: Video) =>
    video.duration
      ?.replace("PT", "")
      .replace("H", "시간 ")
      .replace("M", "분 ")
      .replace("S", "초") || "—";
  const link = (video: Video) => (
    <a
      className="video-identity"
      href={`https://www.youtube.com/watch?v=${encodeURIComponent(video.youtube_id)}`}
      target="_blank"
      rel="noreferrer"
      onClick={() => channelEvent("channel_video_opened", { source: "recent" })}
    >
      <VideoThumbnail src={video.thumbnail} />
      <span>{video.title} ↗</span>
    </a>
  );
  return (
    <section className="report-section public-videos">
      <SectionHeader
        title="공개 영상 목록"
        actions={
          <button
            className="button quiet"
            type="button"
            aria-label="← 성과로 돌아가기"
            onClick={onBack}
          >
            ← 성과
          </button>
        }
      />
      <VideoListScope collectedAt={collectedAt} />
      {loading || videos.length ? (
        <>
          <div className="video-list-controls">
            <label>
              목록 내 제목 검색
              <input
                type="search"
                disabled={loading}
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder="수집한 영상에서 검색"
              />
            </label>
            <label>
              정렬
              <select
                disabled={loading}
                value={sort}
                onChange={(event) => setSort(event.target.value)}
              >
                <option value="recent">최신순</option>
                <option value="views">누적 조회수순</option>
              </select>
            </label>
          </div>
          <p className="small-muted" role="status">
            {loading
              ? "공개 영상을 불러오고 있습니다…"
              : `${number(ordered.length)}개 표시 · 수집 ${number(videos.length)}개`}
          </p>
          {loading ? (
            <VideoPlaceholderRows />
          ) : ordered.length ? (
            <>
              <div
                className="video-desktop-table table-scroll"
                tabIndex={0}
                aria-label="최근 공개 영상 표"
              >
                <table>
                  <thead>
                    <tr>
                      <th scope="col">영상</th>
                      <th scope="col">게시일·길이</th>
                      <th scope="col">누적 조회수</th>
                      <th scope="col">좋아요</th>
                      <th scope="col">댓글</th>
                    </tr>
                  </thead>
                  <tbody>
                    {ordered.map((video) => (
                      <tr key={video.youtube_id}>
                        <td>{link(video)}</td>
                        <td>
                          {video.published_at?.slice(0, 10)}
                          <small className="video-duration">{duration(video)}</small>
                        </td>
                        <td>{number(video.view_count)}</td>
                        <td>{number(video.like_count)}</td>
                        <td>{number(video.comment_count)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <ul className="video-mobile-list">
                {ordered.map((video) => (
                  <li key={video.youtube_id}>
                    {link(video)}
                    <div className="video-mobile-meta">
                      <span>
                        {video.published_at?.slice(0, 10)} · {duration(video)}
                      </span>
                      <strong>조회 {number(video.view_count)}회</strong>
                      <span>
                        좋아요 {number(video.like_count)} · 댓글 {number(video.comment_count)}
                      </span>
                    </div>
                  </li>
                ))}
              </ul>
            </>
          ) : (
            <p className="report-note">검색어와 일치하는 영상이 없습니다.</p>
          )}
          {hasMore ? (
            <div className="form-actions">
              <button
                type="button"
                className="button quiet"
                disabled={loadingMore}
                onClick={onLoadMore}
              >
                {loadingMore ? "불러오는 중…" : "더 보기"}
              </button>
            </div>
          ) : null}
        </>
      ) : (
        <EmptyState
          title="확인된 공개 영상이 없습니다"
          description="공개 영상이 수집되면 이곳에 표시됩니다."
        />
      )}
    </section>
  );
}
