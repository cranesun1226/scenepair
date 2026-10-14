"use client";

import { createContext, useContext, useLayoutEffect, useState, type ReactNode } from "react";
import { subscribeApiCache } from "@/lib/api-read";
import { ConsoleLoadingContext } from "./console-loading-context";
import { readDiscovery } from "@/lib/discovery-data";
import {
  currentSummary,
  SUMMARY_CACHE_AGE,
  SUMMARY_PATH,
  type DiscoverySummary,
} from "@/lib/discovery-summary";

const SummaryContext = createContext<DiscoverySummary | undefined>(undefined);
const SearchContext = createContext("");
export const useDiscoverySummary = () => useContext(SummaryContext);
export function useDiscoverySummaryParams() {
  const initial = useContext(SearchContext);
  return new URLSearchParams(typeof window === "undefined" ? initial : window.location.search);
}

/** Server session carries the count row into the first HTML and loading shells. */
export function DiscoverySummaryProvider({
  scope,
  initial,
  children,
  initialSearch = "",
  proposalChannelPicker = false,
}: {
  scope: string;
  initial?: DiscoverySummary | null;
  children: ReactNode;
  initialSearch?: string;
  proposalChannelPicker?: boolean;
}) {
  const [summary, setSummary] = useState(() => currentSummary(initial));
  useLayoutEffect(() => {
    let stopped = false;
    let timer: ReturnType<typeof setTimeout>;
    let request: AbortController;
    const load = async (force = false) => {
      if (stopped) return;
      clearTimeout(timer);
      request?.abort();
      request = new AbortController();
      const signal = request.signal;
      try {
        const data = await readDiscovery<{ summary: DiscoverySummary | null }>(
          SUMMARY_PATH,
          scope,
          signal,
          SUMMARY_CACHE_AGE,
          force,
        );
        if (!signal.aborted && !stopped) setSummary(currentSummary(data.summary));
      } catch {
        // Keep a bounded as-of value on transport failures. Access-reset clears it.
        if (!signal.aborted && !stopped) setSummary((value) => currentSummary(value));
      } finally {
        if (!signal.aborted && !stopped)
          timer = setTimeout(() => void load(true), SUMMARY_CACHE_AGE);
      }
    };
    // This starts at the shared shell, before deferred list/detail panel effects.
    void load();
    const unsubscribe = subscribeApiCache(() => void load(true));
    const reset = () => {
      stopped = true;
      clearTimeout(timer);
      request?.abort();
      setSummary(undefined);
    };
    window.addEventListener("porturun:access-reset", reset);
    return () => {
      stopped = true;
      clearTimeout(timer);
      request?.abort();
      unsubscribe();
      window.removeEventListener("porturun:access-reset", reset);
    };
  }, [scope]);
  return (
    <SearchContext value={initialSearch}>
      <SummaryContext value={summary}>
        <ConsoleLoadingContext value={{ proposalChannelPicker }}>{children}</ConsoleLoadingContext>
      </SummaryContext>
    </SearchContext>
  );
}
