"use client";

import { useEffect } from "react";
import { ChatIcon } from "./chat-icon";
import { notifyMenuOpen } from "./use-url-tab";
import { isKeyboardActivation } from "@/lib/focus-origin";

export function ChatMenu({ onReady }: { onReady?: (ready: boolean) => void }) {
  useEffect(() => {
    onReady?.(true);
    return () => onReady?.(false);
  }, [onReady]);
  return (
    <div className="chat-menu chat-menu--mobile">
      <button
        type="button"
        className="chat-icon-button chat-menu-trigger"
        aria-label="전체 메뉴"
        onClick={(event) => notifyMenuOpen(isKeyboardActivation(event.detail))}
      >
        <ChatIcon name="menu" />
      </button>
    </div>
  );
}
