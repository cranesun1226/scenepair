"use client";

import { useEffect, useRef } from "react";

let modalCount = 0;
let previousOverflow = "";

/** Native modal dialogs provide focus containment, inert background and focus restoration.
 * Count scroll locks so closing a nested confirmation keeps its parent locked. */
export function useDialog(open: boolean) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = ref.current;
    if (!open || !dialog) return;
    if (modalCount++ === 0) {
      previousOverflow = document.body.style.overflow;
      document.body.style.overflow = "hidden";
    }
    dialog.showModal();
    return () => {
      dialog.close();
      if (--modalCount === 0) document.body.style.overflow = previousOverflow;
    };
  }, [open]);
  return ref;
}
