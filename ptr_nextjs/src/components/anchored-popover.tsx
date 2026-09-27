"use client";

import { createResizeObserver } from "./resize-observer";

import { useLayoutEffect, useRef, useState, type CSSProperties, type ReactNode, type RefObject } from "react";
import { createPortal } from "react-dom";

/** 스크롤 컨테이너와 무관하게 트리거를 따라가고 화면 여유에 따라 위·아래로 열린다. */
export function AnchoredPopover({ anchor, children, className, onDismiss, role, id, labelledBy, width = "anchor" }: { anchor: RefObject<HTMLElement | null>; children: ReactNode; className?: string; onDismiss: () => void; role?: string; id?: string; labelledBy?: string; width?: "anchor" | number }) {
  const body = useRef<HTMLDivElement>(null);
  const [style, setStyle] = useState<CSSProperties>({ position: "fixed", visibility: "hidden" });
  useLayoutEffect(() => {
    function place() {
      const origin = anchor.current?.getBoundingClientRect();
      if (!origin || !body.current) return;
      const margin = 16, gap = 6;
      const viewport = window.visualViewport;
      const vh = viewport?.height ?? window.innerHeight;
      const vw = viewport?.width ?? window.innerWidth;
      const topOffset = viewport?.offsetTop ?? 0;
      const leftOffset = viewport?.offsetLeft ?? 0;
      const topLimit = topOffset + margin;
      const bottomLimit = topOffset + vh - margin;
      const below = Math.max(0, bottomLimit - origin.bottom - gap);
      const above = Math.max(0, origin.top - topLimit - gap);
      const down = below >= Math.min(body.current.scrollHeight, 280) || below >= above;
      const maxHeight = Math.min(360, Math.max(44, down ? below : above), Math.max(1, vh - margin * 2));
      const height = Math.min(body.current.scrollHeight + body.current.offsetHeight - body.current.clientHeight, maxHeight);
      const w = Math.min(width === "anchor" ? Math.max(origin.width, 200) : width, vw - margin * 2);
      const top = Math.max(topLimit, Math.min(down ? origin.bottom + gap : origin.top - gap - height, bottomLimit - height));
      setStyle({ position: "fixed", inset: "auto", left: Math.max(leftOffset + margin, Math.min(origin.left, leftOffset + vw - w - margin)), top, width: w, maxHeight, visibility: "visible", zIndex: 1200 });
    }
    const outside = (event: PointerEvent) => { if (!anchor.current?.contains(event.target as Node) && !body.current?.contains(event.target as Node)) onDismiss(); };
    const escape = (event: KeyboardEvent) => { if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); onDismiss(); (anchor.current?.querySelector("button") || anchor.current)?.focus({ preventScroll: true }); } };
    place();
    const observer = createResizeObserver(place); if (body.current) observer.observe(body.current);
    window.addEventListener("resize", place); window.addEventListener("scroll", place, true);
    window.visualViewport?.addEventListener("resize", place);
    window.visualViewport?.addEventListener("scroll", place);
    document.addEventListener("pointerdown", outside); document.addEventListener("keydown", escape, true);
    return () => { observer.disconnect(); window.removeEventListener("resize", place); window.removeEventListener("scroll", place, true); window.visualViewport?.removeEventListener("resize", place); window.visualViewport?.removeEventListener("scroll", place); document.removeEventListener("pointerdown", outside); document.removeEventListener("keydown", escape, true); };
  }, [anchor, width, onDismiss]);
  return createPortal(<div ref={body} style={style} className={`anchored-popover ${className || ""}`} role={role} id={id} aria-labelledby={labelledBy}>{children}</div>, anchor.current?.closest("dialog[open]") || document.body);
}
