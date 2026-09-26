"use client";

import { createResizeObserver } from "./resize-observer";

import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { PanelContext } from "./panel-context";
import { guardNavigation, useFormProtection } from "./use-unsaved-changes";
import { ChatIcon } from "./chat-icon";
import { useDialog } from "./use-dialog";

/** 넓은 화면에서는 대화와 나란히, 좁은 화면에서는 포커스를 제한하는 전체 시트. */
export function ChatDetailPanel({ title, onClose, children, busy = false, formKey = title }: { title: string; onClose: () => void; children: ReactNode; busy?: boolean; formKey?: string }) {
  // 저장·화면 전환으로 폼이 바뀔 때만 초기화한다. 크기 변경은 작성 상태를 유지한다.
  const protection = useFormProtection(formKey, busy);
  const close = () => guardNavigation(onClose);
  const [host, setHost] = useState<HTMLDivElement | null>(null);
  const [editing, setEditing] = useState(false);
  const [wide, setWide] = useState(false);
  const panel = useDialog(!wide);
  const trigger = useRef<HTMLElement | null>(null);
  useLayoutEffect(() => {
    if (!trigger.current) trigger.current = document.activeElement as HTMLElement | null;
    const node = panel.current?.parentElement;
    const update = () => setWide((node?.getBoundingClientRect().width || 0) >= 960);
    update();
    const observer = createResizeObserver(update); if (node) observer.observe(node);
    return () => observer.disconnect();
  }, []);
  useEffect(() => {
    if (!wide) return;
    const dialog = panel.current;
    const origin = document.activeElement as HTMLElement | null;
    dialog?.show();
    dialog?.focus({ preventScroll: true });
    return () => { dialog?.close(); if (origin?.isConnected) origin.focus({ preventScroll: true }); };
  }, [wide, panel]);
  useEffect(() => () => {
    // React가 dialog를 제거한 후에도 키보드 사용자가 원래 동작으로 돌아간다.
    if (trigger.current?.isConnected) trigger.current.focus({ preventScroll: true });
  }, []);
  // 같은 DOM을 유지해 화면 회전·크기 변경에도 작성 중인 폼이 사라지지 않는다.
  return <><dialog className={`chat-detail-panel ph-no-capture${wide ? "" : " chat-detail-panel--modal"}`} aria-label={title} aria-modal={!wide} ref={panel} tabIndex={-1}
    onCancel={event => { event.preventDefault(); close(); }}
    onKeyDown={event => { if (wide && event.key === "Escape") { event.stopPropagation(); close(); } }}>
    <div className="chat-detail-heading" inert={editing}><h2><button type="button" className="management-title-toggle" onClick={close} disabled={busy} aria-expanded="true">{title}</button></h2><button type="button" className="chat-icon-button" onClick={close} disabled={busy} aria-label={`${title} 닫기`}><ChatIcon name="close" /></button></div>
    <PanelContext value={{ host, setEditing }}><div ref={protection.root} inert={editing} className="chat-tool-body ph-no-capture">{children}</div></PanelContext><div className="panel-subview-host" ref={setHost} />
  </dialog>{protection.dialog}</>;
}
