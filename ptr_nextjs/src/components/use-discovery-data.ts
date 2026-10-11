"use client";

import { useEffect, useRef, useState } from "react";
import { subscribeApiCache } from "@/lib/api-read";
import { DISCOVERY_CACHE_AGE, peekDiscovery, readDiscovery } from "@/lib/discovery-data";

/** The first render can reuse a session-scoped result; changed filters never display old rows. */
export function useDiscoveryData<T>(
  path: string | null,
  scope: string,
  retry = 0,
  maxAge = DISCOVERY_CACHE_AGE,
) {
  const [result, setResult] = useState<{ key: string; data?: T; error?: string }>();
  const attempt = useRef(retry);
  const key = JSON.stringify([scope, path]);
  const cached = path ? peekDiscovery<T>(path, scope, maxAge) : undefined;
  const current = path && result?.key === key ? result : undefined;
  const data = current?.data ?? cached;
  useEffect(() => {
    let controller: AbortController | undefined;
    const load = (force: boolean) => {
      controller?.abort();
      if (!path) return;
      const request = new AbortController();
      controller = request;
      void readDiscovery<T>(path, scope, request.signal, maxAge, force).then(
        (next) => {
          if (!request.signal.aborted) setResult({ key, data: next });
        },
        (error: Error) => {
          if (!request.signal.aborted)
            setResult((previous) => ({
              key,
              data: previous?.key === key ? previous.data : peekDiscovery<T>(path, scope, maxAge),
              error: error.message,
            }));
        },
      );
    };
    load(attempt.current !== retry);
    attempt.current = retry;
    // A proposal/contact mutation refreshes visible results without replacing them with placeholders.
    const unsubscribe = subscribeApiCache(() => {
      if (path) load(true);
      else setResult(undefined);
    });
    const clear = () => {
      controller?.abort();
      setResult({ key, error: "접근 권한을 확인한 뒤 다시 불러와 주세요." });
    };
    window.addEventListener("porturun:access-reset", clear);
    return () => {
      unsubscribe();
      controller?.abort();
      window.removeEventListener("porturun:access-reset", clear);
    };
  }, [path, scope, retry, maxAge, key]);
  return { data, error: current?.error || "", loading: !!path && !data && !current?.error };
}
