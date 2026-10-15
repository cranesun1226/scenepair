"use client";

import type { RoomItem } from "@/lib/chat-summary";
import { ContextPanel } from "./chat-detail-panel";
import { Placeholder } from "./loading-state";

export function ChatInboxPanel({
  rows = [],
  ready = false,
  archived = false,
  error = false,
  open = false,
  onClose = () => {},
  onOpen,
}: {
  rows?: RoomItem[];
  ready?: boolean;
  archived?: boolean;
  error?: boolean;
  open?: boolean;
  onClose?: () => void;
  onOpen?: (id: string) => void;
}) {
  const upcoming = rows
    .filter((item) => item.action.due_at && item.mine)
    .sort((a, b) => Date.parse(a.action.due_at!) - Date.parse(b.action.due_at!))
    .slice(0, 3);
  return (
    <ContextPanel title="협업 확인" open={open} onClose={onClose} autosave>
      <section className="management-section chat-inbox-context" aria-busy={!ready && !error}>
        <h3>{archived ? "보관한 대화" : "다가오는 확인"}</h3>
        <p className="small-muted">
          {archived
            ? "내 목록에서 보관한 대화입니다. 협업과 기록은 유지됩니다."
            : "현재 목록에서 기한이 가까운 협업부터 확인하세요."}
        </p>
        {!ready && !error
          ? [0, 1, 2].map((key) => (
              <div className="chat-upcoming-placeholder" key={key} aria-hidden="true">
                <Placeholder className="skeleton-title" />
                <Placeholder className="skeleton-short" />
              </div>
            ))
          : null}
        {ready && !archived
          ? upcoming.map((item) => (
              <button
                className="chat-upcoming-item"
                type="button"
                key={item.id}
                onClick={() => onOpen?.(item.id)}
              >
                <span>
                  <strong>{item.action.label}</strong>
                  <small>
                    {Array.from(
                      new Set([item.title, ...item.subtitle.split(" · ")].filter(Boolean)),
                    ).join(" · ")}
                  </small>
                </span>
                <span className={item.dDayUrgent ? "urgent" : ""}>{item.dDayLabel}</span>
              </button>
            ))
          : null}
        {error ? (
          <p className="small-muted">목록을 다시 불러오면 확인할 협업이 표시됩니다.</p>
        ) : ready && !archived && !upcoming.length ? (
          <p className="small-muted">현재 목록에 기한이 정해진 할 일이 없습니다.</p>
        ) : null}
        <p className="small-muted chat-inbox-context-hint">
          대화를 열면 해당 협업의 할 일, 조건과 자료를 여기서 함께 볼 수 있습니다.
        </p>
      </section>
    </ContextPanel>
  );
}
