"use client";

import type { VideoDays, VideoOrdering } from "@/lib/home-video-params";

export function HomeVideoFilters({
  ordering,
  days,
  onChange,
  disabled = false,
}: {
  ordering: VideoOrdering;
  days: VideoDays;
  onChange: (ordering: VideoOrdering, days: VideoDays) => void;
  disabled?: boolean;
}) {
  return (
    <div className="home-video-controls">
      <div className="advertiser-sort-options" role="group" aria-label="영상 정렬">
        {(
          [
            ["latest", "최신순"],
            ["views", "조회수순"],
          ] as const
        ).map(([value, label]) => (
          <button
            key={value}
            type="button"
            aria-pressed={ordering === value}
            disabled={disabled}
            onClick={() => onChange(value, days)}
          >
            {label}
          </button>
        ))}
      </div>
      <label className="home-video-period">
        <span>게시 기간</span>
        <select
          value={days}
          disabled={disabled}
          onChange={(event) => onChange(ordering, event.target.value as VideoDays)}
        >
          <option value="all">전체 기간</option>
          <option value="7">최근 7일</option>
          <option value="30">최근 30일</option>
        </select>
      </label>
    </div>
  );
}
