"use client";

import { createResizeObserver } from "./resize-observer";

import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { PanelContext } from "./panel-context";
import { guardNavigation, useFormProtection } from "./use-unsaved-changes";
import { ChatIcon } from "./chat-icon";
import { useDialog } from "./use-dialog";

/** 넓은 화면에서는 대화와 나란히, 좁은 화면에서는 포커스를 제한하는 전체 시트. */
export function ContextPanel({ title, onClose, children, busy = false, formKey = title, autosave = false }: { title: string; onClose: () => void; children: ReactNode; busy?: boolean; formKey?: string; autosave?: boolean }) {
  // 저장·화면 전환으로 폼이 바뀔 때만 초기화한다. 크기 변경은 작성 상태를 유지한다.
  const protection = useFormProtection(formKey, busy, autosave ? false : undefined);
  const close = () => guardNavigation(onClose);
  const [host, setHost] = useState<HTMLDivElement | null>(null);
  const [editing, setEditing] = useState(false);
  const [wide, setWide] = useState<boolean | null>(null);
  const panel = useDialog(wide === false, true, false);
  const trigger = useRef<HTMLElement | null>(null);
  const mode = useRef<boolean | null>(null);
  const resizeFocus = useRef<HTMLElement | null>(null);
  useLayoutEffect(() => {
    if (!trigger.current) trigger.current = document.activeElement as HTMLElement | null;
    const node = panel.current?.parentElement;
    const update = () => {
      const next = (node?.getBoundingClientRect().width || 0) >= 960;
      if (mode.current === next) return;
      if (mode.current !== null && panel.current?.contains(document.activeElement)) resizeFocus.current = document.activeElement as HTMLElement;
      mode.current = next; setWide(next);
    };
    update();
    const observer = createResizeObserver(update); if (node) observer.observe(node);
    return () => observer.disconnect();
  }, []);
  useLayoutEffect(() => {
    if (!wide) return;
    const dialog = panel.current;
    dialog?.show();
    if (!resizeFocus.current) dialog?.focus({ preventScroll: true });
    return () => { dialog?.close(); };
  }, [wide, panel]);
  useLayoutEffect(() => {
    const focused = resizeFocus.current;
    if (!focused) return;
    // Finish the mode change and focus together; delayed close callbacks must not steal it.
    if (focused.isConnected && panel.current?.contains(focused)) focused.focus({ preventScroll: true });
    resizeFocus.current = null;
  }, [wide, panel]);
  useEffect(() => () => {
    // React가 dialog를 제거한 후에도 키보드 사용자가 원래 동작으로 돌아간다.
    if (trigger.current?.isConnected) trigger.current.focus({ preventScroll: true });
  }, []);
  // 같은 DOM을 유지해 화면 회전·크기 변경에도 작성 중인 폼이 사라지지 않는다.
  return <><dialog className={`chat-detail-panel ph-no-capture${wide ? "" : " chat-detail-panel--modal"}`} aria-label={title} aria-modal={wide === false} ref={panel} tabIndex={-1}
    onClick={event => { if (event.target !== event.currentTarget || wide !== false || editing || busy) return; const bounds = event.currentTarget.getBoundingClientRect(); if (event.clientX < bounds.left || event.clientX > bounds.right || event.clientY < bounds.top || event.clientY > bounds.bottom) close(); }}
    onCancel={event => { event.preventDefault(); close(); }}
    onKeyDown={event => { if (wide && event.key === "Escape") { event.stopPropagation(); close(); } }}>
    <div className="chat-detail-heading" inert={editing}><h2><button type="button" className="management-title-toggle" onClick={close} disabled={busy} aria-expanded="true">{title}</button></h2><button type="button" className="chat-icon-button" onClick={close} disabled={busy} aria-label={`${title} 닫기`}><ChatIcon name="close" /></button></div>
    <PanelContext value={{ host, setEditing }}><div ref={protection.root} inert={editing} data-form-autosave={autosave || undefined} className="chat-tool-body ph-no-capture">{children}</div></PanelContext><div className="panel-subview-host" ref={setHost} />
  </dialog>{protection.dialog}</>;
}

export const ChatDetailPanel = ContextPanel;
