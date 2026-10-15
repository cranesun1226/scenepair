"use client";

import { useRef, useState } from "react";
import type { RoomItem } from "@/lib/chat-summary";
import { threadIdentity } from "@/lib/chat-presentation";
import type { ChatWorkspace } from "./use-chat-workspace";
import { guardChatNavigation } from "./use-unsaved-changes";
import { ChatIcon } from "./chat-icon";
import { ConfirmDialog } from "./ui";

export function ChatListArchive({
  item,
  archived = false,
  onChange,
}: {
  item: RoomItem;
  archived?: boolean;
  onChange: (id: string, archived: boolean) => Promise<void>;
}) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const sending = useRef(false);
  const [error, setError] = useState("");
  async function save() {
    if (sending.current) return;
    sending.current = true;
    setBusy(true);
    setError("");
    try {
      await onChange(item.id, !archived);
      setOpen(false);
    } catch (error) {
      setError((error as Error).message);
      setOpen(true);
    } finally {
      sending.current = false;
      setBusy(false);
    }
  }
  const label = archived ? "목록에 복원" : "목록에서 삭제";
  return (
    <>
      <button
        type="button"
        className={archived ? "chat-list-restore" : "chat-list-archive"}
        disabled={busy}
        aria-label={`${label}: ${threadIdentity(item)}`}
        title={label}
        onClick={() =>
          guardChatNavigation(() => {
            setError("");
            if (archived) void save();
            else setOpen(true);
          })
        }
      >
        {archived ? "복원" : <ChatIcon name="trash" />}
      </button>
      <ConfirmDialog
        open={open}
        title={archived ? "대화를 복원할까요?" : "대화를 목록에서 삭제할까요?"}
        description={
          error ||
          (archived
            ? "대화를 내 채팅 목록에 다시 표시합니다."
            : "내 목록에서만 사라지며 협업은 계속 진행됩니다. 보관함에서 복원할 수 있고, 상대방이 새 메시지를 보내면 목록에 다시 표시됩니다.")
        }
        confirmLabel={busy ? "처리 중…" : label}
        danger={!archived}
        busy={busy}
        onCancel={() => setOpen(false)}
        onConfirm={() => void save()}
      />
    </>
  );
}

export function ChatArchiveFeedback({ workspace }: { workspace: ChatWorkspace }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const feedback = workspace.archiveFeedback;
  if (!feedback) return null;
  return (
    <div className="chat-archive-feedback" role="status">
      {error ||
        (feedback.archived
          ? "대화를 목록에서 삭제했습니다. 보관함에서 다시 볼 수 있어요."
          : "대화를 목록에 복원했습니다.")}
      {feedback.archived ? (
        <button
          type="button"
          className="inline-action"
          disabled={busy}
          onClick={async () => {
            setBusy(true);
            setError("");
            try {
              await workspace.setArchived(feedback.id, false);
            } catch (error) {
              setError((error as Error).message);
            } finally {
              setBusy(false);
            }
          }}
        >
          되돌리기
        </button>
      ) : null}
    </div>
  );
}
