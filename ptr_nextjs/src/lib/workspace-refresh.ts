import { startVisibleRefresh } from "./refresh-loop.ts";

/** 현재 대화 목록 또는 알림 집계만 30초마다 확인한다. */
export function startWorkspaceRefresh(refresh: (signal: AbortSignal) => Promise<void>) {
  return startVisibleRefresh(refresh, { interval: 30000, initial: false }).stop;
}
