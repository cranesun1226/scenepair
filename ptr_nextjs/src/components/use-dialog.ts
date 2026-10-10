"use client";

import { useLayoutEffect, useRef } from "react";

let modalCount = 0;
let previousOverflow = "";

/** Native modal dialogs provide focus containment, inert background and focus restoration.
 * Count scroll locks so closing a nested confirmation keeps its parent locked. */
export function useDialog(open: boolean, belowExistingModals = false, restoreFocus = true) {
  const ref = useRef<HTMLDialogElement>(null);
  useLayoutEffect(() => {
    const dialog = ref.current;
    if (!open || !dialog) return;
    const origin = document.activeElement as HTMLElement | null;
    if (modalCount++ === 0) {
      previousOverflow = document.body.style.overflow;
      document.body.style.overflow = "hidden";
    }
    const above = belowExistingModals
      ? Array.from(document.querySelectorAll<HTMLDialogElement>("dialog:modal")).filter(
          (node) => node !== dialog,
        )
      : [];
    dialog.showModal();
    dialog
      .querySelector<HTMLElement>("[data-dialog-initial-focus]")
      ?.focus({ preventScroll: true });
    // A responsive parent must stay below an already open confirmation.
    // Re-enter existing dialogs in their original order without changing their state.
    for (const node of above) {
      node.close();
      node.showModal();
    }
    if (above.length && origin?.isConnected) origin.focus({ preventScroll: true });
    return () => {
      dialog.close();
      if (--modalCount === 0) document.body.style.overflow = previousOverflow;
      // Restore after removal and inert cleanup as well as native close.
      // Responsive parents restore their resize target synchronously instead.
      if (restoreFocus)
        requestAnimationFrame(() => {
          if (origin?.isConnected) origin.focus({ preventScroll: true });
        });
    };
  }, [open, belowExistingModals, restoreFocus]);
  return ref;
}
