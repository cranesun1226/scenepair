import type { RoomFile, RoomMessage } from "@/lib/matching-api";
import { timestamp } from "@/lib/creator-api";
import { ChatIcon } from "./chat-icon";

export function fileSize(size: number) {
  return size >= 1048576
    ? (size / 1048576).toFixed(1) + "MB"
    : Math.max(1, Math.ceil(size / 1024)) + "KB";
}

export function messageDate(value: string) {
  return new Date(value).toLocaleDateString("ko-KR", {
    year: "numeric",
    month: "long",
    day: "numeric",
  });
}

export function MessageTime({ value, unread = false }: { value: string; unread?: boolean }) {
  return (
    <small className="room-time">
      <time dateTime={value} title={timestamp(value)}>
        {new Date(value).toLocaleTimeString("ko-KR", { hour: "numeric", minute: "2-digit" })}
      </time>
      {unread ? <em className="room-peer-unread">읽음 전</em> : null}
    </small>
  );
}

export function UnreadDivider() {
  return (
    <div className="room-unread-divider" role="separator">
      <span>여기부터 새 메시지</span>
    </div>
  );
}

export function ChatBubble({
  message,
  unread,
  files = [],
  fileHref,
  onReply,
  onJump,
}: {
  message: RoomMessage;
  unread?: boolean;
  files?: RoomFile[];
  fileHref?: (id: string) => string;
  onReply?: (message: RoomMessage) => void;
  onJump?: (id: number) => void;
}) {
  const sides: Record<string, string> = {
    operator: "포투런",
    business: "광고주",
    creator: "인플루언서",
  };
  return (
    <div className={`room-bubble${message.mine ? " mine" : ""}`}>
      {!message.mine ? <small className="room-side">{sides[message.side]}</small> : null}
      {message.reply_to ? (
        <button className="chat-quote" onClick={() => onJump?.(message.reply_to!.id)}>
          <small>{sides[message.reply_to.side]}에게 답장</small>
          <span>{message.reply_to.text}</span>
        </button>
      ) : null}
      {message.text ? <p>{message.text}</p> : null}
      {files.length && fileHref ? (
        <div className="room-files">
          {files.map((file) => (
            <a key={file.id} className="room-file" href={fileHref(file.id)}>
              <ChatIcon name="file" />
              <span>
                {file.filename}
                <small>{fileSize(file.size)}</small>
              </span>
            </a>
          ))}
        </div>
      ) : null}
      <MessageTime value={message.created_at} unread={unread} />
      {onReply ? (
        <button className="chat-reply-button" onClick={() => onReply(message)}>
          답장
        </button>
      ) : null}
    </div>
  );
}
