"use client";

import { MoreHorizontal } from "lucide-react";
import { useEffect, useRef, type ReactNode } from "react";

/** 보조 작업은 펼쳐 보고, Escape나 바깥 클릭으로 닫을 수 있다. */
export function DisclosureActions({ label = "더보기", children }: { label?: string; children: ReactNode }) {
  const details = useRef<HTMLDetailsElement>(null);
  useEffect(() => {
    function outside(event: PointerEvent) {
      if (details.current?.open && !details.current.contains(event.target as Node)) details.current.open = false;
    }
    document.addEventListener("pointerdown", outside);
    return () => document.removeEventListener("pointerdown", outside);
  }, []);
  return <details ref={details} className="disclosure-actions" onKeyDown={event => {
    if (event.key === "Escape" && details.current?.open) {
      event.preventDefault(); details.current.open = false; details.current.querySelector("summary")?.focus();
    }
  }}>
    <summary><MoreHorizontal aria-hidden="true" /><span>{label}</span></summary>
    <div className="disclosure-actions-panel">{children}</div>
  </details>;
}
