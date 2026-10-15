import { LoadingCount } from "./loading-state";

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
    <header className="chat-home-header">
      <h2>채팅</h2>
      <p className="chat-home-intro">협업에 필요한 확인을 모았어요.</p>
      <div className="chat-direct-tabs" role="tablist" aria-label="채팅 보기">
        {(
          [
            { key: "mine", label: "내 확인 필요", selected: !archived, id: "chat-direct-tasks" },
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
    </header>
  );
}
