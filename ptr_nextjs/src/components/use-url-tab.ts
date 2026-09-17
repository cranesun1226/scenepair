"use client";

import { useEffect, useState } from "react";

// 채팅 등 다른 URL 상태를 보존하면서 탭을 새로고침·뒤로가기와 동기화한다.
export function useUrlTab(parameter: string, allowed: readonly string[], fallback: string) {
  const [value, setValue] = useState(fallback);
  const choices = allowed.join(",");
  useEffect(() => {
    const read = () => {
      const next = new URL(window.location.href).searchParams.get(parameter) || fallback;
      setValue(choices.split(",").includes(next) ? next : fallback);
    };
    read();
    window.addEventListener("popstate", read);
    return () => window.removeEventListener("popstate", read);
  }, [parameter, choices, fallback]);
  useEffect(() => { window.scrollTo({ top: 0, behavior: "instant" }); }, [value]);
  function select(next: string) {
    if (!allowed.includes(next)) return;
    const url = new URL(window.location.href);
    if (url.searchParams.get(parameter) !== next) {
      url.searchParams.set(parameter, next);
      window.history.pushState(null, "", url);
      window.dispatchEvent(new PopStateEvent("popstate"));
    }
    setValue(next);
  }
  return [value, select] as const;
}
