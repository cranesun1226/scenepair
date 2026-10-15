"use client";

import { createResizeObserver } from "./resize-observer";

import { useContext, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { ConsoleContextHost } from "./console-context-host";
import { PanelContext } from "./panel-context";
import { guardChatNavigation as guardNavigation, useFormProtection } from "./use-unsaved-changes";
import { ChatIcon } from "./chat-icon";
import { useDialog } from "./use-dialog";

export function ContextPanel({
  title,
  onClose,
  children,
  busy = false,
  formKey = title,
  autosave = false,
  open = true,
  returnFocus,
  presentation = "summary",
  backLabel,
  protectForm = true,
  className = "",
}: {
  title: string;
  onClose: () => void;
  children: ReactNode;
  busy?: boolean;
  formKey?: string;
  autosave?: boolean;
  open?: boolean;
  returnFocus?: HTMLElement | null;
  presentation?: "summary" | "task";
  backLabel?: string;
  protectForm?: boolean;
  className?: string;
}) {
  const rail = useContext(ConsoleContextHost);
  const task = presentation === "task";
  // 저장·화면 전환으로 폼이 바뀔 때만 초기화한다. 크기 변경은 작성 상태를 유지한다.
  const protection = useFormProtection(formKey, busy, autosave || !protectForm ? false : undefined);
  const [host, setHost] = useState<HTMLDivElement | null>(null);
  const [editing, setEditing] = useState(false);
  const editingRef = useRef(editing);
  editingRef.current = editing;
  const [wide, setWide] = useState<boolean | null>(null);
  const [carryMobile, setCarryMobile] = useState(false);
  const trigger = useRef<HTMLElement | null>(null);
  const wasVisible = useRef(false);
  const visible = task ? open : wide === true || (wide === false && (open || carryMobile));
  useLayoutEffect(() => {
    if (visible && !wasVisible.current && (task || wide === false))
      trigger.current = document.activeElement as HTMLElement | null;
    wasVisible.current = visible;
  }, [visible, wide, task]);
  const panel = useDialog(wide === false && (open || carryMobile), true, false);
  const close = () =>
    guardNavigation(() => {
      const origin = returnFocus || trigger.current;
      setCarryMobile(false);
      onClose();
      if (task || wide === false)
        requestAnimationFrame(() => {
          const target = origin?.isConnected ? origin : trigger.current;
          const active = document.activeElement;
          // Keep a deliberate move to another control while the panel is closing.
          if (
            active instanceof HTMLElement &&
            active !== document.body &&
            active.isConnected &&
            active !== target &&
            !panel.current?.contains(active)
          )
            return;
          if (
            target?.isConnected &&
            !document.querySelector('dialog:modal[aria-label="저장하지 않은 변경사항"]')
          )
            target.focus({ preventScroll: true });
        });
    });
  const mode = useRef<boolean | null>(null);
  const resizeFocus = useRef<HTMLElement | null>(null);
  useLayoutEffect(() => {
    if (!trigger.current) trigger.current = document.activeElement as HTMLElement | null;
    if (!panel.current) return;
    const node = rail ? document.documentElement : panel.current.parentElement;
    const update = () => {
      const next = (node?.getBoundingClientRect().width || 0) >= (rail ? 921 : 960);
      if (mode.current === next) return;
      if (
        mode.current !== null &&
        (panel.current?.contains(document.activeElement) || editingRef.current)
      ) {
        if (panel.current?.contains(document.activeElement))
          resizeFocus.current = document.activeElement as HTMLElement;
        if (!next) {
          setCarryMobile(true);
          trigger.current = document.querySelector<HTMLElement>(".context-panel-trigger");
        }
      }
      mode.current = next;
      setWide(next);
    };
    update();
    const observer = createResizeObserver(update);
    if (node) observer.observe(node);
    return () => observer.disconnect();
  }, [rail, panel]);
  useLayoutEffect(() => {
    if (!wide || (task && !open)) return;
    const dialog = panel.current;
    const origin = document.activeElement as HTMLElement | null;
    // show()는 body에서 기본 체크박스로 포커스를 옮긴다. 고정 레일은 표시만 한다.
    if (dialog) {
      if (rail) dialog.open = true;
      else dialog.show();
    }
    // 기본 표시하는 PC 레일은 중앙 입력의 포커스를 가져오지 않는다.
    if ((task || !rail) && !resizeFocus.current)
      (dialog?.querySelector<HTMLElement>("[data-dialog-initial-focus]") || dialog)?.focus({
        preventScroll: true,
      });
    else if (rail && !resizeFocus.current && origin?.isConnected)
      origin.focus({ preventScroll: true });
    return () => {
      dialog?.close();
    };
  }, [wide, panel, rail, task, open]);
  const previousTask = useRef(task);
  const taskOrigin = useRef<HTMLElement | null>(null);
  useLayoutEffect(() => {
    if (task) taskOrigin.current = returnFocus || trigger.current;
    else if (previousTask.current) {
      // 저장 후 작업 폼이 요약으로 바뀌어도 키보드 위치를 잃지 않는다.
      const origin = taskOrigin.current;
      const target = (wide || !visible) && origin?.isConnected ? origin : panel.current;
      if (
        document.activeElement === document.body ||
        panel.current?.contains(document.activeElement)
      )
        target?.focus({ preventScroll: true });
    }
    previousTask.current = task;
  }, [task, returnFocus, wide, visible, panel]);
  useLayoutEffect(() => {
    const focused = resizeFocus.current;
    if (!focused) return;
    // Finish the mode change and focus together; delayed close callbacks must not steal it.
    if (focused.isConnected && panel.current?.contains(focused))
      focused.focus({ preventScroll: true });
    resizeFocus.current = null;
  }, [wide, panel]);
  useLayoutEffect(() => {
    if (
      visible ||
      !trigger.current?.isConnected ||
      !panel.current?.contains(document.activeElement)
    )
      return;
    trigger.current.focus({ preventScroll: true });
  }, [visible, panel]);
  // 같은 DOM을 유지해 화면 회전·크기 변경에도 작성 중인 폼이 사라지지 않는다.
  const contents = (
    <>
      <dialog
        className={`chat-detail-panel ph-no-capture${rail ? " chat-detail-panel--rail" : ""}${task ? " chat-detail-panel--task" : ""}${wide ? "" : " chat-detail-panel--modal"} ${className}`}
        aria-label={title}
        aria-modal={wide === false}
        ref={panel}
        tabIndex={-1}
        onClick={(event) => {
          if (event.target !== event.currentTarget || wide !== false || editing || busy) return;
          const bounds = event.currentTarget.getBoundingClientRect();
          if (
            event.clientX < bounds.left ||
            event.clientX > bounds.right ||
            event.clientY < bounds.top ||
            event.clientY > bounds.bottom
          )
            close();
        }}
        onCancel={(event) => {
          event.stopPropagation();
          event.preventDefault();
          close();
        }}
        onKeyDown={(event) => {
          if ((task || (wide && !rail)) && event.key === "Escape") {
            event.preventDefault();
            event.stopPropagation();
            close();
          }
        }}
      >
        <div className="chat-detail-heading" inert={editing}>
          {backLabel ? (
            <button
              type="button"
              className="chat-icon-button"
              disabled={busy}
              aria-label={backLabel}
              onClick={close}
            >
              <ChatIcon name="back" />
            </button>
          ) : null}
          <h2>{title}</h2>
          {!backLabel && (task || !(rail && wide)) ? (
            <button
              type="button"
              className="chat-icon-button"
              onClick={close}
              disabled={busy}
              aria-label={`${title} 닫기`}
            >
              <ChatIcon name="close" />
            </button>
          ) : null}
        </div>
        <PanelContext value={{ host, setEditing }}>
          <div
            ref={protection.root}
            inert={editing}
            data-form-autosave={autosave || undefined}
            className="chat-tool-body ph-no-capture"
          >
            {children}
          </div>
        </PanelContext>
        <div className="panel-subview-host" ref={setHost} />
      </dialog>
      {protection.dialog}
    </>
  );
  return rail === null ? null : rail ? createPortal(contents, rail) : contents;
}

export const ChatDetailPanel = ContextPanel;
