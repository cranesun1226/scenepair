"use client";

import { createResizeObserver } from "./resize-observer";

import { useCallback, useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import type { RoomFile } from "@/lib/matching-api";
import { ChatIcon } from "./chat-icon";
import { fileSize } from "./chat-message";

type Props = {
  text: string;
  onTextChange: (text: string) => void;
  onSend: () => void;
  open: boolean;
  blocked?: boolean;
  reason?: string;
  sending: boolean;
  pending: boolean;
  error?: string;
  onClearError: () => void;
  uploading?: boolean;
  attachmentError?: string;
  files?: RoomFile[];
  onAttach?: (file: File) => void;
  onRemove?: (id: string) => void;
  label?: string;
  placeholder?: string;
};

/** 두 채팅의 입력·키보드·첨부 표현은 공유하고 전송 계약은 각 방에서 관리한다. */
export function ChatComposer({
  text,
  onTextChange,
  onSend,
  open,
  blocked = false,
  reason,
  sending,
  pending,
  error,
  onClearError,
  uploading = false,
  attachmentError,
  files = [],
  onAttach,
  onRemove,
  label = "메시지 입력",
  placeholder = "메시지를 입력하세요",
}: Props) {
  const input = useRef<HTMLTextAreaElement>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const focusAfterSend = useRef(false);
  const hintId = useId();
  const keyboardHintId = useId();
  const [pasteError, setPasteError] = useState("");
  const disabled = blocked || pending || sending;
  const resize = useCallback(() => {
    const node = input.current;
    if (!node) return;
    const max = Math.max(
      44,
      Math.min(192, (window.visualViewport?.height ?? window.innerHeight) * 0.3),
    );
    node.style.maxHeight = `${max}px`;
    node.style.height = "0px";
    node.style.height = `${Math.min(max, Math.max(44, node.scrollHeight))}px`;
  }, []);
  useLayoutEffect(resize, [resize, text, open, pending]);
  useEffect(() => {
    if (sending || pending || !focusAfterSend.current) return;
    focusAfterSend.current = false;
    // Enter 전송으로 잠긴 입력이 다시 열리면 연속 작성을 돕는다. 다른 컨트롤의 포커스는 유지한다.
    if (open && !blocked && document.activeElement === document.body)
      input.current?.focus({ preventScroll: true });
  }, [sending, pending, open, blocked]);
  useEffect(() => {
    const row = input.current?.parentElement;
    let width = 0;
    const observer = createResizeObserver((entries) => {
      const next = entries[0]?.contentRect.width;
      if (next !== width) {
        width = next;
        resize();
      }
    });
    if (row) observer.observe(row);
    window.addEventListener("resize", resize);
    window.visualViewport?.addEventListener("resize", resize);
    return () => {
      observer.disconnect();
      window.removeEventListener("resize", resize);
      window.visualViewport?.removeEventListener("resize", resize);
    };
  }, [resize, open, pending]);

  return (
    <div className="chat-composer-dock ph-no-capture">
      {!open && !pending ? (
        <p className="chat-closed" role="status">
          <ChatIcon name="check" />
          {reason || "종료된 협업입니다. 대화 내용은 기록으로 보관됩니다."}
        </p>
      ) : (
        <>
          {error ? (
            <div className="chat-send-error" role="alert">
              <div>
                <strong>{pending ? "전송 결과 확인 필요" : "전송 실패"}</strong>
                <span>{error}</span>
              </div>
              <button
                type="button"
                className="button quiet"
                disabled={sending || uploading || (blocked && !pending)}
                onClick={onSend}
              >
                {sending ? "확인 중…" : pending ? "전송 결과 확인" : "다시 보내기"}
              </button>
              {!pending ? (
                <button
                  type="button"
                  className="button quiet"
                  onClick={() => {
                    onClearError();
                    input.current?.focus();
                  }}
                >
                  수정하기
                </button>
              ) : (
                <small>같은 메시지로 다시 확인하며, 중복 전송하지 않습니다.</small>
              )}
            </div>
          ) : null}
          {attachmentError ? (
            <div className="chat-send-error chat-attachment-error" role="alert">
              <div>
                <strong>첨부 실패</strong>
                <span>{attachmentError}</span>
              </div>
              {onAttach ? (
                <button
                  type="button"
                  className="button quiet"
                  disabled={disabled || uploading || files.length >= 5}
                  onClick={() => fileInput.current?.click()}
                >
                  다시 첨부
                </button>
              ) : null}
            </div>
          ) : null}
          {blocked ? (
            <p id={hintId} className="chat-send-hint" role="status">
              {reason || "현재 대화를 보낼 수 없습니다."}
            </p>
          ) : null}
          {files.length ? (
            <ul className="composer-files" aria-label="첨부 파일">
              {files.map((file) => (
                <li key={file.id}>
                  <ChatIcon name="file" />
                  <span title={file.filename}>
                    {file.filename}
                    <small>{fileSize(file.size)}</small>
                  </span>
                  <button
                    type="button"
                    className="chat-icon-button"
                    disabled={pending || sending}
                    aria-label={`${file.filename} 첨부 취소`}
                    onClick={() => onRemove?.(file.id)}
                  >
                    <ChatIcon name="close" />
                  </button>
                </li>
              ))}
            </ul>
          ) : null}
          <form
            className={`room-composer${onAttach ? "" : " room-composer--text"}`}
            onSubmit={(event) => {
              event.preventDefault();
              if (!sending && !uploading && !disabled && (text.trim() || files.length)) {
                focusAfterSend.current = document.activeElement === input.current;
                onSend();
              }
            }}
          >
            {onAttach ? (
              <>
                <button
                  type="button"
                  className="chat-icon-button chat-attach"
                  disabled={disabled || uploading || files.length >= 5}
                  aria-label={uploading ? "파일 업로드 중" : "파일 첨부"}
                  title="파일 첨부 · 최대 5개, 각 10MB"
                  onClick={() => fileInput.current?.click()}
                >
                  <ChatIcon name={uploading ? "spinner" : "attach"} />
                </button>
                <input
                  ref={fileInput}
                  type="file"
                  hidden
                  accept=".pdf,.png,.jpg,.jpeg,.txt,.hwp,.docx,.pptx,.xlsx,.zip"
                  onChange={(event) => {
                    const file = event.target.files?.[0];
                    event.target.value = "";
                    if (file) onAttach(file);
                  }}
                />
              </>
            ) : null}
            <textarea
              ref={input}
              aria-label={label}
              aria-describedby={blocked ? hintId : keyboardHintId}
              maxLength={3000}
              rows={1}
              disabled={disabled}
              placeholder={blocked ? "지금은 메시지를 보낼 수 없어요" : placeholder}
              value={text}
              onChange={(event) => {
                setPasteError("");
                onTextChange(event.target.value);
              }}
              onPaste={(event) => {
                const node = event.currentTarget;
                const nextLength =
                  text.length -
                  (node.selectionEnd - node.selectionStart) +
                  event.clipboardData.getData("text/plain").length;
                if (nextLength > 3000) {
                  event.preventDefault();
                  setPasteError(
                    "3,000자를 넘는 내용은 붙여넣을 수 없습니다. 작성한 내용은 유지했습니다. 나누어 보내주세요.",
                  );
                }
              }}
              onKeyDown={(event) => {
                if (
                  event.key === "Enter" &&
                  !event.shiftKey &&
                  !event.nativeEvent.isComposing &&
                  event.nativeEvent.keyCode !== 229 &&
                  window.matchMedia("(pointer: fine)").matches
                ) {
                  event.preventDefault();
                  event.currentTarget.form?.requestSubmit();
                }
              }}
            />
            <button
              className="chat-icon-button chat-send"
              type="submit"
              disabled={disabled || uploading || (!text.trim() && !files.length)}
              aria-label={sending ? "메시지 전송 중" : "메시지 보내기"}
              title="메시지 보내기"
            >
              <ChatIcon name={sending ? "spinner" : "send"} />
            </button>
          </form>
          {text.length >= 2700 ? (
            <span className="chat-composer-count">
              {text.length.toLocaleString("ko-KR")} / 3,000자
            </span>
          ) : null}
          {pasteError ? (
            <p className="chat-send-hint" role="alert">
              {pasteError}
            </p>
          ) : null}
          <div className="chat-composer-help">
            <span id={keyboardHintId} className="chat-keyboard-hint">
              Enter 전송 · Shift+Enter 줄바꿈
            </span>
            {text || files.length || pending ? (
              <details className="chat-draft-help">
                <summary>초안 보관 안내</summary>
                <p>
                  방을 옮겨도 이 콘솔에서 초안을 유지합니다. 새로고침하거나 콘솔을 떠나면
                  사라집니다.
                </p>
              </details>
            ) : null}
          </div>
        </>
      )}
    </div>
  );
}
