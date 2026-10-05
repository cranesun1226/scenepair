"use client";

import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useDialog } from "./use-dialog";

type Guard = { blocked: () => boolean; busy: () => boolean; request: (action: () => void) => void };
const guards = new Map<symbol, Guard>();
let bypass = 0;
export function afterFormSaved(action: () => void) {
  proceed(action);
}
function proceed(action: () => void) {
  bypass++;
  try {
    action();
  } finally {
    bypass--;
  }
}

/** A navigation is one transaction, even when it changes several URL parameters. */
export function guardNavigation(action: () => void) {
  if (!bypass && [...guards.values()].some((item) => item.busy())) return false;
  const guard = !bypass && [...guards.values()].reverse().find((item) => item.blocked());
  if (guard) {
    guard.request(action);
    return false;
  }
  proceed(action);
  return true;
}

export function useUnsavedChanges(
  dirty: boolean | (() => boolean),
  busy = false,
  save?: () => Promise<boolean>,
  onDiscard?: () => void,
) {
  const current = useRef({ dirty, busy, save, onDiscard });
  current.current = { dirty, busy, save, onDiscard };
  const [pending, setPending] = useState<{ action: () => void } | null>(null);
  const [saving, setSaving] = useState(false);
  const id = useRef(Symbol("form"));
  const isDirty = () =>
    typeof current.current.dirty === "function" ? current.current.dirty() : current.current.dirty;
  function request(action: () => void) {
    if (current.current.busy) return;
    if (!isDirty()) {
      proceed(action);
      return;
    }
    setPending({ action });
  }
  useLayoutEffect(() => {
    const key = id.current;
    guards.set(key, {
      blocked: () => isDirty() || current.current.busy,
      busy: () => current.current.busy,
      request,
    });
    return () => {
      guards.delete(key);
    };
  }, []);
  useEffect(() => {
    if (!dirty && !busy) return;
    const leave = (event: BeforeUnloadEvent) => {
      if (!isDirty() && !current.current.busy) return;
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", leave);
    return () => window.removeEventListener("beforeunload", leave);
  }, [dirty, busy]);
  const close = () => setPending(null);
  const discard = () => {
    const action = pending?.action;
    close();
    if (action)
      proceed(() => {
        current.current.onDiscard?.();
        action();
      });
  };
  const saveAndLeave = async () => {
    if (saving || !current.current.save) return;
    setSaving(true);
    try {
      if (await current.current.save()) discard();
      else close();
    } finally {
      setSaving(false);
    }
  };
  return {
    request,
    dialog: (
      <UnsavedPrompt
        open={!!pending}
        busy={saving || busy}
        onContinue={close}
        onDiscard={discard}
        onSave={save ? () => void saveAndLeave() : undefined}
      />
    ),
  };
}

function UnsavedPrompt({
  open,
  busy,
  onContinue,
  onDiscard,
  onSave,
}: {
  open: boolean;
  busy: boolean;
  onContinue: () => void;
  onDiscard: () => void;
  onSave?: () => void;
}) {
  const dialog = useDialog(open);
  if (!open) return null;
  return createPortal(
    <dialog
      ref={dialog}
      className="modal-overlay"
      aria-label="저장하지 않은 변경사항"
      aria-modal="true"
      onCancel={(event) => {
        event.preventDefault();
        if (!busy) onContinue();
      }}
    >
      <div className="modal-card" tabIndex={-1}>
        <h3>저장하지 않은 변경사항이 있어요</h3>
        <p>이동하면 작성 중인 내용이 사라집니다.</p>
        <div className="modal-actions">
          <button
            className="button primary"
            type="button"
            autoFocus
            disabled={busy}
            onClick={onContinue}
          >
            계속 작성
          </button>
          <button className="button quiet" type="button" disabled={busy} onClick={onDiscard}>
            변경 버리기
          </button>
          {onSave ? (
            <button className="button quiet" type="button" disabled={busy} onClick={onSave}>
              {busy ? "저장 중…" : "초안 저장 후 이동"}
            </button>
          ) : null}
        </div>
      </div>
    </dialog>,
    document.body,
  );
}

/** Capture changes in small dialog forms without persisting their private input. */
export function useFormProtection(
  key: string,
  busy = false,
  explicitDirty?: boolean,
  save?: () => Promise<boolean>,
) {
  const root = useRef<HTMLDivElement>(null);
  const initial = useRef("");
  const interacted = useRef(false);
  const snapshot = () =>
    JSON.stringify(
      Array.from(
        root.current?.querySelectorAll<
          HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement | HTMLButtonElement
        >("input,textarea,select,[role=combobox],[role=radio],button[aria-pressed]") || [],
      )
        .filter((node) => !node.closest("[data-form-autosave],[data-form-navigation]"))
        .map((node) => [
          node.getAttribute("name") || node.getAttribute("aria-label") || node.id,
          node instanceof HTMLInputElement && ["checkbox", "radio"].includes(node.type)
            ? node.checked
            : "value" in node && !node.hasAttribute("role")
              ? node.value
              : (node.getAttribute("aria-checked") ??
                node.getAttribute("aria-pressed") ??
                node.textContent),
        ]),
    );
  useLayoutEffect(() => {
    interacted.current = false;
    initial.current = snapshot();
  }, [key]);
  useLayoutEffect(() => {
    if (!interacted.current) initial.current = snapshot();
  });
  useEffect(() => {
    const node = root.current;
    if (!node) return;
    const change = (event: Event) => {
      const target = event.target as HTMLElement;
      if (target.closest("[data-form-autosave],[data-form-navigation]")) return;
      if (
        event.type === "click" &&
        !target.closest("[role=option],[role=radio],button[aria-pressed]")
      )
        return;
      interacted.current = true;
      // 네이티브 input 중 재렌더하면 React의 change 처리 전 값이 되돌아간다.
      // 이동 경고가 필요할 때 기준값과 현재 입력을 비교한다.
    };
    node.addEventListener("input", change);
    node.addEventListener("change", change);
    node.addEventListener("click", change);
    return () => {
      node.removeEventListener("input", change);
      node.removeEventListener("change", change);
      node.removeEventListener("click", change);
    };
  });
  return {
    root,
    ...useUnsavedChanges(
      () => explicitDirty ?? (interacted.current && snapshot() !== initial.current),
      busy,
      save,
    ),
  };
}

/** Restore the current history entry before asking; cancel keeps Back usable. */
export function useGuardedHistory() {
  useLayoutEffect(() => {
    const push = window.history.pushState.bind(window.history);
    const replace = window.history.replaceState.bind(window.history);
    const state = (value: unknown, index: number) => ({
      ...(value && typeof value === "object" ? value : {}),
      __consoleIndex: index,
    });
    let index = Number(window.history.state?.__consoleIndex ?? 0);
    let restoring: (() => void) | null = null;
    replace(state(window.history.state, index), "");
    window.history.pushState = (data, unused, url) => {
      push(state(data, ++index), unused, url);
    };
    // Next also replaces the destination entry during popstate. Preserve that entry's
    // own index so cancelling Back cannot relabel the previous entry as the current one.
    window.history.replaceState = (data, unused, url) => {
      replace(state(data, Number(window.history.state?.__consoleIndex ?? index)), unused, url);
    };
    const pop = (event: PopStateEvent) => {
      const next = Number(event.state?.__consoleIndex ?? index - 1);
      if (restoring) {
        event.stopImmediatePropagation();
        const finish = restoring;
        restoring = null;
        index = next;
        finish();
        return;
      }
      const active = [...guards.values()].reverse();
      const guard =
        !bypass && (active.find((item) => item.busy()) || active.find((item) => item.blocked()));
      if (!guard || next === index) {
        index = next;
        return;
      }
      event.stopImmediatePropagation();
      const delta = next - index;
      restoring = () =>
        guard.request(() => {
          restoring = () =>
            window.dispatchEvent(new PopStateEvent("popstate", { state: window.history.state }));
          window.history.go(delta);
        });
      window.history.go(-delta);
    };
    window.addEventListener("popstate", pop, true);
    return () => {
      window.history.pushState = push;
      window.history.replaceState = replace;
      window.removeEventListener("popstate", pop, true);
    };
  }, []);
}
