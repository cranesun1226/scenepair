"use client";
import { refreshedPageItems } from "@/lib/chat-pages";

import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { message } from "@/lib/creator-api";
import { matchingApi, type ThreadSummary } from "@/lib/matching-api";
import {
  recentFirst,
  conversationRecentFirst,
  summaryItem,
  type RoomItem,
} from "@/lib/chat-summary";
import { startWorkspaceRefresh } from "@/lib/workspace-refresh";
import { readPinnedThreads, PINNED_THREADS_KEY } from "@/lib/chat-pins";
import type { RoomDraft } from "./collab-room";
import { useUnsavedChanges } from "./use-unsaved-changes";

export type WorkspaceMode = "overview" | "sidebar";
export type WorkspaceGroup = "pinned" | "active" | "before" | "history" | "queue";
export type Attention = "mine" | "unread" | "waiting";
export type WorkspaceFilters = {
  q?: string;
  mine?: boolean;
  unread?: boolean;
  attention?: Attention;
  group?: "active" | "before" | "history";
  archived?: boolean;
};
type WirePage = { items: ThreadSummary[]; count: number; next_cursor: string | null };
type WireView = {
  groups: Partial<Record<WorkspaceGroup, WirePage>>;
  counts: Record<string, number>;
  unread: number;
  tab_counts?: { mine: number; archived: number };
  attention_counts?: Partial<Record<Attention, number>>;
  archive_supported?: boolean;
};
type Page = { items: RoomItem[]; count: number; next_cursor: string | null };
export type WorkspaceView = {
  groups: Partial<Record<WorkspaceGroup, Page>>;
  counts: Record<string, number>;
  unread: number;
  tabCounts?: { mine: number; archived: number };
  attentionCounts: Partial<Record<Attention, number>>;
  attentionSupported: boolean | null;
  archiveSupported: boolean;
  loading: boolean;
  ready: boolean;
  countsReady?: boolean;
  error: string;
};
const empty = (): WorkspaceView => ({
  groups: {},
  counts: {},
  unread: 0,
  attentionCounts: {},
  attentionSupported: null,
  archiveSupported: false,
  loading: false,
  ready: false,
  error: "",
});

export function useChatWorkspace(side: "business" | "creator", csrf: string, active: boolean) {
  const [archiveFeedback, setArchiveFeedback] = useState<{ id: string; archived: boolean } | null>(
    null,
  );
  const prefix = side === "business" ? "business" : "matching";
  const [views, setViews] = useState<Record<WorkspaceMode, WorkspaceView>>({
    overview: empty(),
    sidebar: empty(),
  });
  const [extras, setExtras] = useState<Record<string, RoomItem>>({});
  const extraState = useRef(extras);
  useLayoutEffect(() => {
    extraState.current = extras;
  }, [extras]);
  const [pinError, setPinError] = useState("");
  const [drafts, setDrafts] = useState<Record<string, RoomDraft>>({});
  const [draftEpoch, setDraftEpoch] = useState(0);
  const draftGeneration = useRef(0);
  const draftMemory = useRef(drafts);
  useLayoutEffect(() => {
    draftMemory.current = drafts;
  }, [drafts]);
  const rememberDraft = useCallback(
    (id: string, draft: RoomDraft) => {
      if (draftEpoch !== draftGeneration.current) return;
      setDrafts((previous) => ({ ...previous, [id]: draft }));
    },
    [draftEpoch],
  );
  const clearDrafts = useCallback(() => {
    draftGeneration.current++;
    draftMemory.current = {};
    setDrafts({});
    setDraftEpoch(draftGeneration.current);
  }, []);
  const draftProtection = useUnsavedChanges(
    () =>
      Object.values(draftMemory.current).some(
        (draft) => !!draft.text || !!draft.files.length || !!draft.pending || !!draft.reply,
      ),
    false,
    undefined,
    clearDrafts,
    "chat-draft",
  );
  useEffect(() => {
    window.addEventListener("porturun:access-reset", clearDrafts);
    return () => window.removeEventListener("porturun:access-reset", clearDrafts);
  }, [clearDrafts]);
  const overviewControls = {
    query: useState(""),
    attention: useState<Attention | "all">("mine"),
    mine: useState(false),
    unread: useState(false),
    archived: useState(false),
    section: useState<"all" | "active" | "before" | "history">("all"),
    limits: useState({ active: 20, before: 20, history: 20 }),
  };
  const overviewScroll = useRef(0);
  const readOverviewScroll = useCallback(() => overviewScroll.current, []);
  const rememberOverviewScroll = useCallback((position: number) => {
    overviewScroll.current = position;
  }, []);
  const state = useRef(views);
  useLayoutEffect(() => {
    state.current = views;
  }, [views]);
  const filters = useRef<Partial<Record<WorkspaceMode, WorkspaceFilters>>>({});
  const remembered = useRef<Partial<Record<WorkspaceMode, WorkspaceFilters>>>({});
  const loadedAt = useRef<Partial<Record<WorkspaceMode, number>>>({});
  const pending = useRef(
    new Map<string, { controller: AbortController; promise: Promise<void>; dirty?: boolean }>(),
  );
  const pinning = useRef(new Set<string>());
  const lifetime = useRef(0);

  const load = useCallback(
    (
      mode: WorkspaceMode,
      group?: WorkspaceGroup,
      more = false,
      outerSignal?: AbortSignal,
    ): Promise<void> => {
      if (!csrf) return Promise.resolve();
      const values = filters.current[mode] || {};
      const params = new URLSearchParams({ view: mode });
      const limit = more
        ? 20
        : Math.min(
            50,
            Math.max(
              20,
              ...Object.values(state.current[mode].groups).map((page) => page?.items.length || 0),
            ),
          );
      params.set("limit", String(limit));
      if (values.q) params.set("q", values.q);
      if (values.mine) params.set("mine", "1");
      if (values.unread) params.set("unread", "1");
      if (values.attention) params.set("attention", values.attention);
      if (values.archived) params.set("archived", "1");
      params.set("sessions", "1");
      params.set("queue", "1");
      if (mode === "overview") {
        params.set("attention_counts", "1");
        params.set("queue", "1");
      }
      if (values.group) params.set("group", values.group);
      if (group) {
        params.set("group", group);
        const cursor = state.current[mode].groups[group]?.next_cursor;
        if (more && cursor) params.set("cursor", cursor);
      }
      const key = `${mode}:${group || "head"}`;
      const identity = params.toString();
      const existing = pending.current.get(key);
      if (existing) return existing.promise;
      const controller = new AbortController();
      const generation = lifetime.current;
      const abort = () => controller.abort();
      if (outerSignal?.aborted) return Promise.resolve();
      outerSignal?.addEventListener("abort", abort, { once: true });
      setViews((current) => ({
        ...current,
        [mode]: { ...current[mode], loading: true, error: "", countsReady: false },
      }));
      // Private counters have their own short path; rows and room context can follow.
      const countParams = new URLSearchParams(params);
      countParams.set("counts_only", "1");
      if (mode === "overview") countParams.set("tab_counts", "1");
      const countRequest =
        !more && !group
          ? matchingApi<Pick<WireView, "counts" | "unread" | "attention_counts" | "tab_counts">>(
              `${prefix}/workspace/?${countParams}`,
              undefined,
              undefined,
              controller.signal,
              { scope: csrf, maxAge: 0, priority: "high" },
            )
              .then((data) => {
                if (controller.signal.aborted || generation !== lifetime.current) return;
                setViews((current) => ({
                  ...current,
                  [mode]: current[mode].loading
                    ? {
                        ...current[mode],
                        counts: data.counts,
                        unread: data.unread ?? current[mode].unread,
                        tabCounts: data.tab_counts ?? current[mode].tabCounts,
                        attentionCounts: data.attention_counts || {},
                        attentionSupported: data.attention_counts != null,
                        countsReady: true,
                      }
                    : current[mode],
                }));
              })
              .catch(() => {})
          : Promise.resolve();
      const promise = countRequest
        .then(() => {
          if (controller.signal.aborted || generation !== lifetime.current) return;
          return matchingApi<WireView>(
            `${prefix}/workspace/?${identity}`,
            undefined,
            undefined,
            controller.signal,
          )
            .then((data) => {
              if (controller.signal.aborted || generation !== lifetime.current) return;
              const ids = new Set(
                Object.values(data.groups).flatMap(
                  (page) => page?.items.map((item) => item.id) || [],
                ),
              );
              setExtras((current) =>
                Object.fromEntries(Object.entries(current).filter(([id]) => !ids.has(id))),
              );
              setViews((current) => {
                const groups = { ...current[mode].groups };
                for (const [key, page] of Object.entries(data.groups)) {
                  if (!page) continue;
                  const groupKey = key as WorkspaceGroup;
                  const incoming = page.items.map(summaryItem);
                  const old = current[mode].groups[groupKey];
                  groups[groupKey] = {
                    ...page,
                    items: refreshedPageItems(old?.items || [], incoming, more).sort(
                      mode === "sidebar" ? conversationRecentFirst : recentFirst,
                    ),
                  };
                }
                loadedAt.current[mode] = Date.now();
                return {
                  ...current,
                  [mode]: {
                    groups,
                    counts: data.counts,
                    unread: data.unread,
                    tabCounts: current[mode].tabCounts,
                    attentionCounts: data.attention_counts || {},
                    attentionSupported: data.attention_counts != null,
                    archiveSupported: data.archive_supported === true,
                    loading: false,
                    ready: true,
                    countsReady: true,
                    error: "",
                  },
                };
              });
            })
            .catch((error) => {
              if (controller.signal.aborted || generation !== lifetime.current) return;
              setViews((current) => ({
                ...current,
                [mode]: {
                  ...current[mode],
                  loading: false,
                  error: error.message,
                  ...(error.code === "VERIFICATION_REQUIRED" ||
                  error.code === "NOT_FOUND" ||
                  error.code === "LOGIN_REQUIRED"
                    ? {
                        groups: {},
                        counts: {},
                        tabCounts: undefined,
                        ready: false,
                        countsReady: false,
                      }
                    : {}),
                },
              }));
              throw error;
            });
        })
        .finally(() => {
          outerSignal?.removeEventListener("abort", abort);
          if (pending.current.get(key)?.controller === controller) pending.current.delete(key);
        });
      pending.current.set(key, { controller, promise });
      return promise;
    },
    [prefix, csrf],
  );

  useEffect(() => {
    const invalidate = () => {
      for (const [key, request] of pending.current)
        if (!key.startsWith("thread:")) {
          request.controller.abort();
          pending.current.delete(key);
        }
      loadedAt.current = {};
      setViews((current) => ({
        overview: { ...current.overview, ready: false },
        sidebar: { ...current.sidebar, ready: false },
      }));
      for (const mode of Object.keys(filters.current) as WorkspaceMode[]) void load(mode);
    };
    window.addEventListener("porturun:archive-changed", invalidate);
    return () => window.removeEventListener("porturun:archive-changed", invalidate);
  }, [load]);

  const watch = useCallback(
    (mode: WorkspaceMode, values: WorkspaceFilters) => {
      const old = JSON.stringify(remembered.current[mode]);
      filters.current[mode] = values;
      remembered.current[mode] = values;
      if (old !== JSON.stringify(values)) {
        for (const [key, request] of pending.current)
          if (key.startsWith(`${mode}:`)) {
            request.controller.abort();
            pending.current.delete(key);
          }
        setViews((current) => ({
          ...current,
          [mode]: {
            ...empty(),
            tabCounts: current[mode].tabCounts,
            attentionSupported: current[mode].attentionSupported,
            archiveSupported: current[mode].archiveSupported,
          },
        }));
        loadedAt.current[mode] = 0;
      }
      if (
        csrf &&
        (!state.current[mode].ready ||
          Date.now() - (loadedAt.current[mode] || 0) >= 30000 ||
          old !== JSON.stringify(values))
      )
        void load(mode).catch(() => {});
      return () => {
        delete filters.current[mode];
        for (const [key, request] of pending.current)
          if (key.startsWith(`${mode}:`)) {
            request.controller.abort();
            pending.current.delete(key);
          }
        setViews((current) => ({ ...current, [mode]: { ...current[mode], loading: false } }));
      };
    },
    [load, csrf],
  );

  const refresh = useCallback(
    async (thread?: string, replacedThread?: string) => {
      const selected =
        thread ||
        (typeof window === "undefined"
          ? ""
          : new URLSearchParams(window.location.search).get("thread") || "");
      if (!csrf) return;
      if (
        replacedThread &&
        replacedThread !== selected &&
        /^(offer|inquiry|session):[0-9a-f-]{36}$/.test(replacedThread)
      ) {
        // 전환된 문의는 다음 페이지에 남아 있어도 즉시 제거한다.
        for (const [key, request] of pending.current)
          if (key === `thread:${replacedThread}` || !key.startsWith("thread:")) {
            request.controller.abort();
            pending.current.delete(key);
          }
        setExtras((current) => {
          const next = { ...current };
          delete next[replacedThread];
          return next;
        });
        setViews(
          (current) =>
            Object.fromEntries(
              Object.entries(current).map(([mode, view]) => [
                mode,
                {
                  ...view,
                  groups: Object.fromEntries(
                    Object.entries(view.groups).map(([key, page]) => [
                      key,
                      page
                        ? {
                            ...page,
                            items: page.items.filter((item) => item.id !== replacedThread),
                          }
                        : page,
                    ]),
                  ),
                },
              ]),
            ) as Record<WorkspaceMode, WorkspaceView>,
        );
      }
      if (/^(offer|inquiry|session):[0-9a-f-]{36}$/.test(selected)) {
        const key = `thread:${selected}`;
        const existing = pending.current.get(key);
        if (existing) {
          existing.dirty = true;
          return existing.promise;
        }
        const controller = new AbortController();
        const generation = lifetime.current;
        const promise = matchingApi<{ items: ThreadSummary[] }>(
          `${prefix}/workspace/?thread=${encodeURIComponent(selected)}&sessions=${selected.startsWith("session:") ? "1" : "resolve"}`,
          undefined,
          undefined,
          controller.signal,
        )
          .then((data) => {
            if (controller.signal.aborted || generation !== lifetime.current) return;
            const item = summaryItem(data.items[0]);
            const previous =
              Object.values(state.current.overview.groups)
                .flatMap((page) => page?.items || [])
                .find((row) => row.id === item.id) ||
              Object.values(state.current.sidebar.groups)
                .flatMap((page) => page?.items || [])
                .find((row) => row.id === item.id) ||
              extraState.current[item.id];
            setExtras((current) => ({ ...current, [item.id]: item }));
            setViews((current) => {
              const result = { ...current };
              for (const mode of ["overview", "sidebar"] as const) {
                const groups = { ...current[mode].groups };
                for (const key of Object.keys(groups) as WorkspaceGroup[]) {
                  const page = groups[key]!;
                  if (page.items.some((row) => row.id === item.id))
                    groups[key] = {
                      ...page,
                      items: page.items
                        .map((row) => (row.id === item.id ? item : row))
                        .sort(mode === "sidebar" ? conversationRecentFirst : recentFirst),
                    };
                }
                result[mode] = {
                  ...current[mode],
                  groups,
                  unread: Math.max(
                    0,
                    current[mode].unread + (previous ? item.unread - previous.unread : 0),
                  ),
                };
              }
              return result;
            });
            // 필터·단계·고정 변경은 해당 뷰의 서버 분류를 다시 적용한다.
            for (const mode of Object.keys(filters.current) as WorkspaceMode[]) {
              const values = filters.current[mode];
              const previous =
                Object.values(state.current[mode].groups)
                  .flatMap((page) => page?.items || [])
                  .find((row) => row.id === item.id) || extraState.current[item.id];
              const searchChanged =
                values?.q &&
                previous &&
                [previous.title, previous.subtitle, previous.stage, previous.action.label].join(
                  "\n",
                ) !== [item.title, item.subtitle, item.stage, item.action.label].join("\n");
              if (
                replacedThread ||
                !previous ||
                previous.section !== item.section ||
                (mode !== "sidebar" && previous.pinned !== item.pinned) ||
                searchChanged ||
                (values?.mine && previous.mine !== item.mine) ||
                (values?.unread && !!previous.unread !== !!item.unread) ||
                !!values?.attention
              )
                void load(mode).catch(() => {});
            }
          })
          .catch((error) => {
            if (controller.signal.aborted || generation !== lifetime.current) return;
            if (["NOT_FOUND", "VERIFICATION_REQUIRED", "LOGIN_REQUIRED"].includes(error.code)) {
              setExtras((current) => {
                const next = { ...current };
                delete next[selected];
                return next;
              });
              setViews({ overview: empty(), sidebar: empty() });
            }
            throw error;
          })
          .finally(() => {
            const request = pending.current.get(key);
            if (request?.controller !== controller) return;
            pending.current.delete(key);
            if (request.dirty && !controller.signal.aborted && generation === lifetime.current)
              void refresh(selected).catch(() => {});
          });
        pending.current.set(key, { controller, promise });
        return promise;
      }
      await Promise.all(
        (Object.keys(filters.current) as WorkspaceMode[]).map((mode) => load(mode)),
      );
    },
    [prefix, csrf, load],
  );

  useLayoutEffect(() => {
    lifetime.current++;
    remembered.current = {};
    loadedAt.current = {};
    setViews({ overview: empty(), sidebar: empty() });
    setExtras({});
    setPinError("");
    setArchiveFeedback(null);
    overviewControls.query[1]("");
    overviewControls.attention[1]("mine");
    clearDrafts();
    overviewControls.mine[1](false);
    overviewControls.unread[1](false);
    overviewControls.section[1]("all");
    overviewControls.archived[1](false);
    overviewControls.limits[1]({ active: 20, before: 20, history: 20 });
    overviewScroll.current = 0;
    return () => {
      lifetime.current++;
      for (const request of pending.current.values()) request.controller.abort();
      pending.current.clear();
    };
  }, [csrf, side, clearDrafts]);

  useEffect(() => {
    if (!csrf) return;
    return startWorkspaceRefresh(async (signal) => {
      const modes = (Object.keys(filters.current) as WorkspaceMode[]).filter(
        (mode) => active || mode === "sidebar",
      );
      if (modes.length)
        await Promise.all(
          modes.flatMap((mode) => [
            load(mode, undefined, false, signal),
            ...(mode === "sidebar" && state.current.sidebar.groups.history
              ? [load(mode, "history", false, signal)]
              : []),
          ]),
        );
      else await matchingApi(`${prefix}/workspace/?counts_only=1`, undefined, undefined, signal);
    });
  }, [active, csrf, prefix, load]);

  useEffect(() => {
    const clear = (event: Event) => {
      lifetime.current++;
      for (const request of pending.current.values()) request.controller.abort();
      pending.current.clear();
      const error =
        (event as CustomEvent).detail === "ACCESS_DENIED" ? message("ACCESS_DENIED") : "";
      setViews({ overview: { ...empty(), error }, sidebar: { ...empty(), error } });
      setExtras({});
      loadedAt.current = {};
    };
    const hidden = () => {
      if (document.visibilityState !== "visible") {
        for (const request of pending.current.values()) request.controller.abort();
        pending.current.clear();
        setViews((current) => ({
          overview: { ...current.overview, loading: false },
          sidebar: { ...current.sidebar, loading: false },
        }));
      }
    };
    document.addEventListener("visibilitychange", hidden);
    window.addEventListener("porturun:access-reset", clear);
    return () => {
      document.removeEventListener("visibilitychange", hidden);
      window.removeEventListener("porturun:access-reset", clear);
    };
  }, []);

  // 기존 로컬 고정을 권한 검사하는 POST로 이전한다. 실패하면 다음 진입에 재시도한다.
  useEffect(() => {
    if (!csrf) return;
    const controller = new AbortController();
    const migrate = async () => {
      const legacy = readPinnedThreads(window.localStorage);
      if (!legacy.length) return;
      for (const thread of legacy) {
        try {
          await matchingApi(
            `${prefix}/chat-pins/`,
            csrf,
            { thread, pinned: true },
            controller.signal,
          );
        } catch (error) {
          if (
            controller.signal.aborted ||
            !(error instanceof Error) ||
            !["NOT_FOUND", "VALIDATION_ERROR"].includes((error as { code?: string }).code || "")
          )
            return;
        }
      }
      if (controller.signal.aborted) return;
      try {
        window.localStorage.removeItem(PINNED_THREADS_KEY);
      } catch {}
      await Promise.all(
        (Object.keys(filters.current) as WorkspaceMode[]).map((mode) => load(mode)),
      );
    };
    void migrate().catch(() => {});
    return () => controller.abort();
  }, [csrf, prefix, load]);

  const items = useMemo(
    () => [
      ...new Map(
        [
          ...Object.values(views).flatMap((view) =>
            Object.values(view.groups).flatMap((page) => page?.items || []),
          ),
          ...Object.values(extras),
        ].map((item) => [item.id, item]),
      ).values(),
    ],
    [views, extras],
  );
  const setArchived = useCallback(
    async (id: string, archived: boolean) => {
      const epoch = lifetime.current;
      await matchingApi(`${prefix}/chat-archive/`, csrf, { thread: id, archived });
      if (epoch !== lifetime.current) return;
      setArchiveFeedback({ id, archived });
      window.dispatchEvent(new CustomEvent("porturun:archive-changed"));
    },
    [csrf, prefix],
  );
  const togglePin = useCallback(
    async (id: string) => {
      if (pinning.current.has(id)) return;
      pinning.current.add(id);
      setPinError("");
      try {
        await matchingApi(`${prefix}/chat-pins/`, csrf, {
          thread: id,
          pinned: !items.find((row) => row.id === id)?.pinned,
        });
        await refresh(id);
      } catch (error) {
        setPinError((error as Error).message);
      } finally {
        pinning.current.delete(id);
      }
    },
    [csrf, prefix, items, refresh],
  );
  return {
    items,
    views,
    overviewControls,
    readOverviewScroll,
    rememberOverviewScroll,
    drafts,
    rememberDraft,
    draftEpoch,
    draftDialog: draftProtection.dialog,
    pinnedIds: items.filter((item) => item.pinned).map((item) => item.id),
    pinError,
    togglePin,
    setArchived,
    archiveFeedback,
    watch,
    load,
    refresh,
  };
}

export type ChatWorkspace = ReturnType<typeof useChatWorkspace>;
export function useWorkspaceView(
  workspace: ChatWorkspace,
  mode: WorkspaceMode,
  q = "",
  mine = false,
  unread = false,
  enabled = true,
  attention?: Attention,
  group?: "active" | "before" | "history",
  archived = false,
) {
  const [term, setTerm] = useState(q);
  useEffect(() => {
    const timer = setTimeout(() => setTerm(q), 300);
    return () => clearTimeout(timer);
  }, [q]);
  useEffect(
    () =>
      enabled
        ? workspace.watch(mode, { q: term, mine, unread, attention, group, archived })
        : undefined,
    [workspace.watch, mode, term, mine, unread, enabled, attention, group, archived],
  );
  return workspace.views[mode];
}
