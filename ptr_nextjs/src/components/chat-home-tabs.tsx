"use client";

import type { Attention } from "./use-chat-workspace";
import { LoadingCount } from "./loading-state";

const TABS = [
  { key: "mine", label: "내 할 일" },
  { key: "unread", label: "새 소식" },
  { key: "waiting", label: "응답 대기" },
] as const;

export function ChatHomeTabs({
  value = "mine",
  counts = {},
  pending = false,
  disabled = false,
  onSelect,
}: {
  value?: Attention | "all";
  counts?: Partial<Record<Attention, number>>;
  pending?: boolean;
  disabled?: boolean;
  onSelect?: (key: Attention) => void;
}) {
  return (
    <div className="chat-home-tabs" role="tablist" aria-label="협업 업무">
      {TABS.map(({ key, label }, index) => (
        <button
          type="button"
          role="tab"
          key={key}
          id={`chat-home-${key}`}
          aria-controls="chat-home-results"
          aria-selected={value === key}
          tabIndex={value === key || (value === "all" && index === 0) ? 0 : -1}
          disabled={disabled}
          onClick={() => onSelect?.(key)}
          onKeyDown={(event) => {
            if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
            event.preventDefault();
            const next =
              event.key === "Home"
                ? 0
                : event.key === "End"
                  ? 2
                  : (index + (event.key === "ArrowRight" ? 1 : 2)) % 3;
            onSelect?.(TABS[next].key);
            document.getElementById(`chat-home-${TABS[next].key}`)?.focus();
          }}
        >
          {label}{" "}
          <span className="chat-home-count">
            {counts[key] != null ? counts[key] : pending ? <LoadingCount /> : "—"}
          </span>
        </button>
      ))}
    </div>
  );
}
