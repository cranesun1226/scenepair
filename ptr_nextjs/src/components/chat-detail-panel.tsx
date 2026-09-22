"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";
import { Modal } from "./ui";

/** 넓은 화면에서는 대화와 나란히, 좁은 화면에서는 포커스를 제한하는 전체 시트. */
export function ChatDetailPanel({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  const [wide, setWide] = useState(false);
  const panel = useRef<HTMLElement>(null);
  useEffect(() => {
    const query = window.matchMedia("(min-width: 1320px)");
    const update = () => setWide(query.matches);
    update(); query.addEventListener("change", update);
    return () => query.removeEventListener("change", update);
  }, []);
  useEffect(() => {
    if (!wide) return;
    const origin = document.activeElement as HTMLElement | null;
    panel.current?.focus();
    return () => { if (origin?.isConnected) origin.focus({ preventScroll: true }); };
  }, [wide]);
  const content = <div className="chat-tool-body ph-no-capture">{children}</div>;
  if (!wide) return <Modal title={title} variant="sheet" onClose={onClose}>{content}</Modal>;
  return <aside className="chat-detail-panel ph-no-capture" aria-label={title} ref={panel} tabIndex={-1} onKeyDown={event => { if (event.key === "Escape") { event.stopPropagation(); onClose(); } }}>
    <div className="chat-detail-heading"><h2>{title}</h2><button type="button" className="button quiet" onClick={onClose} aria-label={`${title} 닫기`}>×</button></div>
    {content}
  </aside>;
}
