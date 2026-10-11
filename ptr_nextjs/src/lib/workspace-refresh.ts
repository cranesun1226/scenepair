import { startVisibleRefresh } from "./refresh-loop.ts";

export function startWorkspaceRefresh(refresh: (signal: AbortSignal) => Promise<void>) {
  return startVisibleRefresh(refresh, { interval: 30000, initial: false }).stop;
}
