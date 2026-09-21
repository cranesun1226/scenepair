"use client";

import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { pruneSelectionsForTab, type ConsoleRole } from "@/lib/console-nav";
import { detailHistoryAction } from "@/lib/url-notice";

export const useIsomorphicLayoutEffect = typeof window === "undefined" ? useEffect : useLayoutEffect;

/** 협업 스레드 선택을 같은 화면의 워크스페이스에 알리는 내부 이벤트. */
export const THREAD_EVENT = "porturun:thread-change";

export function notifyThreadChange() {
  window.dispatchEvent(new Event(THREAD_EVENT));
}

/** 모바일 드로어를 여는 내부 이벤트. 채팅 메인의 목록 복귀가 쓴다. */
export const MENU_OPEN_EVENT = "porturun:open-menu";

export function notifyMenuOpen() {
  window.dispatchEvent(new Event(MENU_OPEN_EVENT));
}

/** 조합된 URL을 단일 push로 반영한다. 이미 같은 주소면 히스토리를 늘리지 않는다. */
export function pushUrlOnce(url: URL) {
  if (url.href !== window.location.href) window.history.pushState(null, "", url);
}

function readParameter(parameter: string, allowed: readonly string[], fallback: string) {
  const next = new URL(window.location.href).searchParams.get(parameter) || fallback;
  return allowed.includes(next) ? next : fallback;
}

// 채팅 등 다른 URL 상태를 보존하면서 탭을 새로고침·뒤로가기와 동기화한다.
// 첫 렌더는 서버와 같은 fallback으로 맞추고 페인트 전에 URL 값으로 확정해 탭 깜빡임을 막는다.
export function useUrlTab(parameter: string, allowed: readonly string[], fallback: string, options?: { pruneSelections?: ConsoleRole }) {
  const [value, setValue] = useState(fallback);
  const choices = allowed.join(",");
  useIsomorphicLayoutEffect(() => {
    const sync = () => setValue(readParameter(parameter, choices.split(","), fallback));
    sync();
    window.addEventListener("popstate", sync);
    return () => window.removeEventListener("popstate", sync);
  }, [parameter, choices, fallback]);
  function select(next: string) {
    if (!allowed.includes(next)) return;
    const url = new URL(window.location.href);
    const changed = url.searchParams.get(parameter) !== next;
    url.searchParams.set(parameter, next);
    // 탭이 실제로 바뀔 때만 다른 탭의 선택을 정리한다. 같은 탭 클릭은 손대지 않는다.
    if (changed && options?.pruneSelections) pruneSelectionsForTab(url, options.pruneSelections, next);
    if (changed) {
      window.history.pushState(null, "", url);
      // 선택 정리가 스레드를 지웠을 수 있으므로 패널·메인 구독자에게도 알린다.
      notifyThreadChange();
    }
    window.scrollTo({ top: 0, behavior: "instant" });
    setValue(next);
  }
  return [value, select] as const;
}

// 목록·상세 전환 상태를 URL 파라미터와 양방향 동기화한다.
// 목록→상세 진입만 push하고, 상세→상세·닫기·필터 변경은 replace한다.
// 뒤로가기로 열린 상세를 닫을 때는 history.back()으로 목록 항목에 복귀한다.
export function useDetailUrl(parameter: string) {
  const [selected, setSelected] = useState(() => typeof window === "undefined" ? "" : new URLSearchParams(window.location.search).get(parameter) || "");
  const [detailOpen, setDetailOpen] = useState(() => typeof window !== "undefined" && new URLSearchParams(window.location.search).get(parameter) !== null);
  const pushedRef = useRef(false);
  const prevOpenRef = useRef<boolean | null>(null);

  useEffect(() => {
    const sync = () => {
      const fromUrl = new URLSearchParams(window.location.search).get(parameter) || "";
      pushedRef.current = fromUrl !== "";
      if (fromUrl) { setSelected(fromUrl); setDetailOpen(true); }
      else setDetailOpen(false);
    };
    window.addEventListener("popstate", sync);
    return () => window.removeEventListener("popstate", sync);
  }, [parameter]);

  useEffect(() => {
    const url = new URL(window.location.href);
    const next = detailOpen && selected ? selected : null;
    const action = detailHistoryAction(url.searchParams.get(parameter), next, prevOpenRef.current);
    prevOpenRef.current = detailOpen;
    if (action === "none") return;
    if (next) url.searchParams.set(parameter, next);
    else url.searchParams.delete(parameter);
    if (action === "push") { window.history.pushState(null, "", url); pushedRef.current = true; }
    else { window.history.replaceState(null, "", url); if (!next) pushedRef.current = false; }
  }, [parameter, selected, detailOpen]);

  function closeDetailView() {
    if (pushedRef.current) window.history.back();
    else setDetailOpen(false);
  }
  return { selected, setSelected, detailOpen, setDetailOpen, closeDetailView } as const;
}
