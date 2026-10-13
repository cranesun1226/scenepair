"use client";

import { useLayoutEffect, useRef, useState } from "react";
import { HOME_CATEGORY_OPTIONS } from "@/lib/home-categories";
import type { HomeCategory } from "@/lib/matching-api";

type Props = {
  categories?: HomeCategory[];
  legacyTopics?: { keyword: string; videos: number }[];
  loading: boolean;
  error: string;
  onRetry: () => void;
  topic: string;
  query: string;
  onSelect: (query: string, topic: string) => void;
  onPrefetch: (topic: string) => void;
};

export function HomeCategoryFilters({
  categories,
  legacyTopics,
  loading,
  error,
  onRetry,
  topic,
  query,
  onSelect,
  onPrefetch,
}: Props) {
  const [expanded, setExpanded] = useState(false);
  const buttons = useRef(new Map<string, HTMLButtonElement>());
  const focusSelected = useRef("");
  useLayoutEffect(() => {
    const value = focusSelected.current || topic || (!query ? "all" : "");
    const button = buttons.current.get(value);
    if (button && focusSelected.current) button.focus({ preventScroll: true });
    const scroller = button?.parentElement;
    if (button && scroller && !expanded) {
      const item = button.getBoundingClientRect();
      const container = scroller.getBoundingClientRect();
      if (item.left < container.left) scroller.scrollLeft += item.left - container.left;
      else if (item.right > container.right) scroller.scrollLeft += item.right - container.right;
    }
    focusSelected.current = "";
  }, [expanded, topic, query, categories]);
  const options: (Pick<HomeCategory, "id" | "label" | "default"> & { videos?: number })[] =
    HOME_CATEGORY_OPTIONS.map((row) => ({
      ...row,
      videos: categories?.find((item) => item.id === row.id)?.videos,
    }));
  const selected = options.find((row) => `category:${row.id}` === topic);
  const visible = options.filter((row) => expanded || row.default || row.id === selected?.id);
  function select(next: string) {
    focusSelected.current = next;
    setExpanded(false);
    onSelect(query, next);
  }
  return (
    <div className="home-category-controls">
      <div
        className={`home-topic-filters${expanded ? " home-topic-filters--expanded" : ""}`}
        role="group"
        aria-label="영상 주제"
        aria-busy={loading}
        id="home-category-options"
      >
        <button
          type="button"
          ref={(button) => {
            if (button) buttons.current.set("all", button);
            else buttons.current.delete("all");
          }}
          aria-pressed={!topic && !query}
          onClick={() => {
            focusSelected.current = "all";
            setExpanded(false);
            onSelect("", "");
          }}
        >
          전체
        </button>
        {visible?.map((row) => {
          const value = `category:${row.id}`;
          return (
            <button
              key={row.id}
              ref={(button) => {
                if (button) buttons.current.set(value, button);
                else buttons.current.delete(value);
              }}
              type="button"
              aria-pressed={topic === value}
              disabled={row.videos === 0}
              title={
                row.videos === undefined ? undefined : `${row.videos.toLocaleString("ko-KR")}편`
              }
              onClick={() => select(value)}
              onPointerEnter={() => {
                if (row.videos) onPrefetch(value);
              }}
              onFocus={() => {
                if (row.videos) onPrefetch(value);
              }}
            >
              {row.label}
            </button>
          );
        })}
        {/* A previous server can finish rolling out without breaking saved keyword URLs. */}
        {!categories &&
          !loading &&
          legacyTopics?.slice(0, 8).map((row) => (
            <button
              key={row.keyword}
              type="button"
              aria-pressed={topic === row.keyword}
              onClick={() => onSelect(query, row.keyword)}
            >
              {row.keyword}
            </button>
          ))}
        {error ? (
          <button className="inline-action" type="button" onClick={onRetry}>
            분야 다시 불러오기
          </button>
        ) : null}
        {options.length > 0 && (
          <button
            type="button"
            aria-expanded={expanded}
            aria-controls="home-category-options"
            onClick={() => setExpanded((value) => !value)}
          >
            {expanded ? "접기" : "더보기"}
          </button>
        )}
      </div>
      {expanded && (
        <p className="small-muted home-category-status">
          28개 분야 · 영상이 없는 분야는 선택할 수 없어요.
        </p>
      )}
    </div>
  );
}
