"use client";

import { useEffect, useLayoutEffect, useState } from "react";
import { guardNavigation } from "./use-unsaved-changes";
import { pruneSelectionsForTab, type ConsoleRole } from "@/lib/console-nav";
import { productLocationTab, writeProductTab, type Product } from "@/lib/product-routing";
import { markPanelNavigation } from "@/lib/panel-performance";

export const useIsomorphicLayoutEffect =
  typeof window === "undefined" ? useEffect : useLayoutEffect;

/** 협업 스레드 선택을 같은 화면의 워크스페이스에 알리는 내부 이벤트. */
export const THREAD_EVENT = "porturun:thread-change";

export function notifyThreadChange() {
  window.dispatchEvent(new Event(THREAD_EVENT));
}

/** 모바일 드로어를 여는 내부 이벤트. 채팅 메인의 목록 복귀가 쓴다. */
export const MENU_OPEN_EVENT = "porturun:open-menu";

export function notifyMenuOpen(keyboard = false) {
  window.dispatchEvent(new CustomEvent(MENU_OPEN_EVENT, { detail: { keyboard } }));
}

/** 조합된 URL을 단일 push로 반영한다. 이미 같은 주소면 히스토리를 늘리지 않는다. */
export function pushUrlOnce(url: URL) {
  if (url.href !== window.location.href) window.history.pushState(null, "", url);
}

function readParameter(
  parameter: string,
  allowed: readonly string[],
  fallback: string,
  product?: Product,
) {
  const url = new URL(window.location.href);
  const next =
    url.searchParams.get(parameter) || (product && productLocationTab(product, url)) || fallback;
  return allowed.includes(next) ? next : fallback;
}

// 채팅 등 다른 URL 상태를 보존하면서 탭을 새로고침·뒤로가기와 동기화한다.
// 첫 렌더는 서버와 같은 fallback으로 맞추고 페인트 전에 URL 값으로 확정해 탭 깜빡임을 막는다.
export function useUrlTab(
  parameter: string,
  allowed: readonly string[],
  fallback: string,
  options?: {
    pruneSelections?: ConsoleRole;
    preserveScroll?: boolean;
    initial?: string;
    product?: Product;
    routeProduct?: Product;
  },
) {
  const [value, setValue] = useState(
    options?.initial && allowed.includes(options.initial) ? options.initial : fallback,
  );
  const choices = allowed.join(",");
  const product = options?.product;
  useIsomorphicLayoutEffect(() => {
    const sync = () => setValue(readParameter(parameter, choices.split(","), fallback, product));
    sync();
    window.addEventListener("popstate", sync);
    return () => window.removeEventListener("popstate", sync);
  }, [parameter, choices, fallback, product]);
  function select(next: string) {
    guardNavigation(() => selectUnchecked(next), { preserveChatDrafts: next === "workspace" });
  }
  function selectUnchecked(next: string) {
    if (!allowed.includes(next)) return;
    const url = new URL(window.location.href);
    const changed = readParameter(parameter, allowed, fallback, product) !== next;
    if (product) writeProductTab(url, product, next, options?.routeProduct);
    else url.searchParams.set(parameter, next);
    // 탭이 실제로 바뀔 때만 다른 탭의 선택을 정리한다. 같은 탭 클릭은 손대지 않는다.
    if (changed && options?.pruneSelections)
      pruneSelectionsForTab(url, options.pruneSelections, next);
    if (changed) {
      markPanelNavigation(parameter, next);
      window.history.pushState(null, "", url);
      // 선택 정리가 스레드를 지웠을 수 있으므로 패널·메인 구독자에게도 알린다.
      notifyThreadChange();
    }
    if (!options?.preserveScroll) window.scrollTo({ top: 0, behavior: "instant" });
    setValue(next);
  }
  function replace(next: string) {
    if (!allowed.includes(next)) return;
    const url = new URL(window.location.href);
    if (product) writeProductTab(url, product, next, options?.routeProduct);
    else url.searchParams.set(parameter, next);
    window.history.replaceState(null, "", url);
    setValue(next);
  }
  return [value, select, replace] as const;
}

export function useThreadId() {
  const [threadId, setThreadId] = useState("");
  useIsomorphicLayoutEffect(() => {
    const sync = () => setThreadId(new URLSearchParams(window.location.search).get("thread") || "");
    sync();
    window.addEventListener("popstate", sync);
    window.addEventListener(THREAD_EVENT, sync);
    return () => {
      window.removeEventListener("popstate", sync);
      window.removeEventListener(THREAD_EVENT, sync);
    };
  }, []);
  return threadId;
}
