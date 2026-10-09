"use client";

import { useEffect, useId, useRef, useState } from "react";
import { ChatIcon } from "./chat-icon";
import { notifyMenuOpen } from "./use-url-tab";
import { isKeyboardActivation } from "@/lib/focus-origin";

export function ChatMenu({ onReady }: { onReady?: (ready: boolean) => void }) {
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const viaKeyboard = useRef(false);
  const id = useId();
  useEffect(() => {
    onReady?.(true);
    return () => onReady?.(false);
  }, [onReady]);
  useEffect(() => {
    if (!open) return;
    if (viaKeyboard.current)
      Array.from(
        root.current?.querySelectorAll<HTMLButtonElement>('[role="menuitem"]:not(:disabled)') || [],
      )
        .find((item) => item.getClientRects().length)
        ?.focus({ preventScroll: true });
    const outside = (event: PointerEvent) => {
      if (!root.current?.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener("pointerdown", outside);
    return () => document.removeEventListener("pointerdown", outside);
  }, [open]);
  function act(detail: number) {
    setOpen(false);
    if (isKeyboardActivation(detail)) trigger.current?.focus({ preventScroll: true });
    notifyMenuOpen(isKeyboardActivation(detail));
  }
  return (
    <div
      ref={root}
      className="chat-menu chat-menu--mobile"
      onBlur={(event) => {
        // Safari의 버튼 클릭은 잠시 body로 포커스를 옮긴다. 클릭이 실행되기 전에 메뉴를 제거하지 않는다.
        if (event.relatedTarget && !event.currentTarget.contains(event.relatedTarget))
          setOpen(false);
      }}
      onKeyDown={(event) => {
        if (event.key === "Escape" && open) {
          event.preventDefault();
          event.stopPropagation();
          setOpen(false);
          trigger.current?.focus({ preventScroll: true });
        }
        if (!["ArrowDown", "ArrowUp", "Home", "End"].includes(event.key)) return;
        event.preventDefault();
        if (!open) {
          viaKeyboard.current = true;
          setOpen(true);
          return;
        }
        const items = Array.from(
          root.current?.querySelectorAll<HTMLButtonElement>('[role="menuitem"]:not(:disabled)') ||
            [],
        ).filter((item) => item.getClientRects().length);
        const index = items.indexOf(document.activeElement as HTMLButtonElement);
        items[
          event.key === "Home"
            ? 0
            : event.key === "End"
              ? items.length - 1
              : (index + (event.key === "ArrowUp" ? -1 : 1) + items.length) % items.length
        ]?.focus();
      }}
    >
      <button
        ref={trigger}
        type="button"
        className="chat-icon-button chat-more-trigger"
        aria-label="대화 더보기"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={open ? id : undefined}
        onClick={(event) => {
          viaKeyboard.current = isKeyboardActivation(event.detail);
          setOpen((value) => !value);
        }}
      >
        <ChatIcon name="more" />
      </button>
      {open ? (
        <div id={id} className="chat-menu-items" role="menu" aria-label="대화 메뉴">
          <button
            type="button"
            role="menuitem"
            className="chat-menu-global"
            onClick={(event) => act(event.detail)}
          >
            <ChatIcon name="menu" />
            전체 메뉴
          </button>
        </div>
      ) : null}
    </div>
  );
}
