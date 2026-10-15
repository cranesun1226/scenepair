import { LoadingCount } from "./loading-state";
import { ConsolePageHeader } from "./console-page-header";

export function ChatDirectTabs({
  archived = false,
  counts,
  onChange,
}: {
  archived?: boolean;
  counts?: Partial<{ mine: number; archived: number }>;
  onChange?: (archived: boolean) => void;
}) {
  return (
    <div className="chat-home-header">
      <ConsolePageHeader
        title="채팅"
        description="상대와 대화를 이어가고 협업을 함께 확인하세요."
      />
      <div className="chat-direct-tabs" role="tablist" aria-label="채팅 보기">
        {(
          [
            { key: "mine", label: "대화", selected: !archived, id: "chat-direct-tasks" },
            { key: "archived", label: "보관함", selected: archived, id: "chat-direct-archive" },
          ] as const
        ).map((tab) => (
          <button
            key={tab.key}
            id={tab.id}
            type="button"
            role="tab"
            aria-selected={tab.selected}
            aria-controls="chat-home-results"
            disabled={!onChange}
            onClick={() => onChange?.(tab.key === "archived")}
          >
            <span>{tab.label}</span>
            <span className="chat-direct-count">
              {counts?.[tab.key] !== undefined ? (
                counts[tab.key]!.toLocaleString("ko-KR")
              ) : (
                <LoadingCount />
              )}
            </span>
          </button>
        ))}
      </div>
    </div>
  );
}
