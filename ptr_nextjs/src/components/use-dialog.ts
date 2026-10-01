"use client";

import { useEffect, useRef } from "react";

let modalCount = 0;
let previousOverflow = "";

/** Native modal dialogs provide focus containment, inert background and focus restoration.
 * Count scroll locks so closing a nested confirmation keeps its parent locked. */
export function useDialog(open: boolean, belowExistingModals = false) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = ref.current;
    if (!open || !dialog) return;
    const origin = document.activeElement as HTMLElement | null;
    if (modalCount++ === 0) {
      previousOverflow = document.body.style.overflow;
      document.body.style.overflow = "hidden";
    }
    const above = belowExistingModals ? Array.from(document.querySelectorAll<HTMLDialogElement>("dialog:modal")).filter(node => node !== dialog) : [];
    dialog.showModal();
    // A responsive parent must stay below an already open confirmation.
    // Re-enter existing dialogs in their original order without changing their state.
    for (const node of above) { node.close(); node.showModal(); }
    if (above.length && origin?.isConnected) origin.focus({ preventScroll: true });
    return () => {
      dialog.close();
      if (--modalCount === 0) document.body.style.overflow = previousOverflow;
      // React may remove the native dialog before its passive cleanup runs.
      // Restore nested form focus after removal instead of relying on native close alone.
      requestAnimationFrame(() => { if (origin?.isConnected) origin.focus({ preventScroll: true }); });
    };
  }, [open, belowExistingModals]);
  return ref;
}
