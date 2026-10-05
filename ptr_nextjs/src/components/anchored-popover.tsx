"use client";

import { createResizeObserver } from "./resize-observer";

import { useLayoutEffect, useRef, type ReactNode, type RefObject } from "react";
import { createPortal } from "react-dom";

/** 스크롤 컨테이너와 무관하게 트리거를 따라가고 화면 여유에 따라 위·아래로 열린다. */
export function AnchoredPopover({
  anchor,
  children,
  className,
  onDismiss,
  role,
  id,
  label,
  labelledBy,
  width = "anchor",
}: {
  anchor: RefObject<HTMLElement | null>;
  children: ReactNode;
  className?: string;
  onDismiss: () => void;
  role?: string;
  id?: string;
  label?: string;
  labelledBy?: string;
  width?: "anchor" | number;
}) {
  const body = useRef<HTMLDivElement>(null);
  const content = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    function place() {
      const trigger = anchor.current,
        popup = body.current;
      if (!trigger || !popup) return;
      const origin = trigger.getBoundingClientRect();
      const margin = 16,
        gap = 6;
      const viewport = window.visualViewport;
      const vh = viewport?.height ?? window.innerHeight;
      const vw = viewport?.width ?? window.innerWidth;
      const topOffset = viewport?.offsetTop ?? 0;
      const leftOffset = viewport?.offsetLeft ?? 0;
      const topLimit = topOffset + margin;
      const bottomLimit = topOffset + vh - margin;

      // 스크롤 영역에서 사라진 트리거의 안내가 다른 콘텐츠 위에 남지 않는다.
      let visibleTop = topOffset,
        visibleBottom = topOffset + vh;
      let visibleLeft = leftOffset,
        visibleRight = leftOffset + vw;
      for (
        let parent = trigger.parentElement;
        parent && parent !== document.body;
        parent = parent.parentElement
      ) {
        const css = getComputedStyle(parent);
        const rect = parent.getBoundingClientRect();
        if (/(auto|scroll|hidden|clip)/.test(css.overflowY)) {
          visibleTop = Math.max(visibleTop, rect.top + parent.clientTop);
          visibleBottom = Math.min(
            visibleBottom,
            rect.top + parent.clientTop + parent.clientHeight,
          );
        }
        if (/(auto|scroll|hidden|clip)/.test(css.overflowX)) {
          visibleLeft = Math.max(visibleLeft, rect.left + parent.clientLeft);
          visibleRight = Math.min(visibleRight, rect.left + parent.clientLeft + parent.clientWidth);
        }
      }
      if (
        !trigger.isConnected ||
        !origin.width ||
        !origin.height ||
        origin.bottom <= visibleTop ||
        origin.top >= visibleBottom ||
        origin.right <= visibleLeft ||
        origin.left >= visibleRight
      ) {
        onDismiss();
        return;
      }

      // 최종 폭으로 줄바꿈을 먼저 계산한다. 이전에 제한된 높이나 임의의
      // 280px 기준으로 방향을 정하면 위쪽에 여유가 있어도 목록이 잘린다.
      const w = Math.max(
        1,
        Math.min(width === "anchor" ? Math.max(origin.width, 200) : width, vw - margin * 2),
      );
      const scrollTop = popup.scrollTop;
      popup.style.width = `${w}px`;
      popup.style.maxHeight = "360px";
      const chrome = popup.offsetHeight - popup.clientHeight;
      const height = Math.min(360, popup.scrollHeight + chrome);
      const below = Math.max(0, bottomLimit - origin.bottom - gap);
      const above = Math.max(0, origin.top - topLimit - gap);
      const down = below >= height || (above < height && below >= above);
      const maxHeight = Math.min(360, down ? below : above);
      const css = getComputedStyle(popup);
      if (maxHeight <= chrome + parseFloat(css.paddingTop) + parseFloat(css.paddingBottom)) {
        onDismiss();
        return;
      }
      popup.style.maxHeight = `${maxHeight}px`;
      const actualHeight = popup.getBoundingClientRect().height;
      popup.style.left = `${Math.max(leftOffset + margin, Math.min(origin.left, leftOffset + vw - w - margin))}px`;
      popup.style.top = `${down ? origin.bottom + gap : origin.top - gap - actualHeight}px`;
      popup.style.visibility = "visible";
      popup.scrollTop = scrollTop;
    }
    const outside = (event: PointerEvent | FocusEvent) => {
      if (
        !anchor.current?.contains(event.target as Node) &&
        !body.current?.contains(event.target as Node)
      )
        onDismiss();
    };
    const escape = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        event.stopPropagation();
        onDismiss();
        (anchor.current?.querySelector("button") || anchor.current)?.focus({ preventScroll: true });
      }
    };
    place();
    const observer = createResizeObserver(place);
    if (body.current) observer.observe(body.current);
    if (content.current) observer.observe(content.current);
    if (anchor.current) observer.observe(anchor.current);
    window.addEventListener("resize", place);
    window.addEventListener("scroll", place, true);
    window.visualViewport?.addEventListener("resize", place);
    window.visualViewport?.addEventListener("scroll", place);
    document.addEventListener("pointerdown", outside);
    document.addEventListener("focusin", outside);
    document.addEventListener("keydown", escape, true);
    return () => {
      observer.disconnect();
      window.removeEventListener("resize", place);
      window.removeEventListener("scroll", place, true);
      window.visualViewport?.removeEventListener("resize", place);
      window.visualViewport?.removeEventListener("scroll", place);
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("focusin", outside);
      document.removeEventListener("keydown", escape, true);
    };
  }, [anchor, width, onDismiss]);
  return createPortal(
    <div
      ref={body}
      style={{ position: "fixed", inset: "auto", visibility: "hidden", zIndex: 1200 }}
      className={`anchored-popover ${className || ""}`}
      role={role}
      id={id}
      aria-label={label}
      aria-labelledby={labelledBy}
    >
      <div ref={content} className="anchored-popover-content">
        {children}
      </div>
    </div>,
    anchor.current?.closest("dialog[open]") || document.body,
  );
}
