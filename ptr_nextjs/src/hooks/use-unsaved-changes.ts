"use client";

import { useEffect, useRef } from "react";

type NavigationEventLike = Event & {
  destination?: { url?: string };
  downloadRequest?: string | null;
  hashChange?: boolean;
};

export function useUnsavedChanges(dirty: boolean) {
  const dirtyRef = useRef(dirty);
  dirtyRef.current = dirty;

  useEffect(() => {
    let accepted = false;
    let restoringHistory = false;
    let resetTimer: number | undefined;
    const message = "저장하지 않은 입력 내용이 있어요. 이 화면을 나갈까요?";
    const allowCurrentNavigation = () => {
      accepted = true;
      window.clearTimeout(resetTimer);
      resetTimer = window.setTimeout(() => { accepted = false; }, 1_000);
    };
    const leave = (event: BeforeUnloadEvent) => {
      if (!dirtyRef.current || accepted) return;
      event.preventDefault();
      event.returnValue = "";
    };
    const navigateWithLink = (event: MouseEvent) => {
      if (!dirtyRef.current || accepted) return;
      const link = event.target instanceof Element ? event.target.closest<HTMLAnchorElement>("a[href]") : null;
      const sameDocument = link?.origin === location.origin && link.pathname === location.pathname && link.search === location.search;
      if (!link || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || link.target === "_blank" || sameDocument) return;
      if (!window.confirm(message)) { event.preventDefault(); event.stopPropagation(); return; }
      allowCurrentNavigation();
    };
    const navigateWithBrowser = (event: Event) => {
      if (!dirtyRef.current || accepted) return;
      const navigationEvent = event as NavigationEventLike;
      if (!event.cancelable || navigationEvent.hashChange || navigationEvent.downloadRequest) return;
      if (navigationEvent.destination?.url === location.href) return;
      if (!window.confirm(message)) { event.preventDefault(); return; }
      allowCurrentNavigation();
    };
    const navigateWithHistory = () => {
      if (restoringHistory) {
        restoringHistory = false;
        accepted = false;
        window.clearTimeout(resetTimer);
        return;
      }
      if (!dirtyRef.current || accepted) return;
      if (window.confirm(message)) { allowCurrentNavigation(); return; }
      restoringHistory = true;
      allowCurrentNavigation();
      window.history.forward();
    };
    const navigation = (window as Window & { navigation?: EventTarget }).navigation;
    window.addEventListener("beforeunload", leave);
    window.addEventListener("popstate", navigateWithHistory);
    navigation?.addEventListener("navigate", navigateWithBrowser);
    document.addEventListener("click", navigateWithLink, true);
    return () => {
      window.clearTimeout(resetTimer);
      window.removeEventListener("beforeunload", leave);
      window.removeEventListener("popstate", navigateWithHistory);
      navigation?.removeEventListener("navigate", navigateWithBrowser);
      document.removeEventListener("click", navigateWithLink, true);
    };
  }, []);
}
