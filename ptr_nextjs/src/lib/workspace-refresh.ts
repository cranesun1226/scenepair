/** Subscribe once for the app shell, independently of its active tab. */
export function startWorkspaceRefresh(refresh: (signal: AbortSignal) => Promise<void>) {
  const controller = new AbortController();
  let pending = false;
  async function run() {
    if (pending || document.visibilityState !== "visible" || controller.signal.aborted) return;
    pending = true;
    try { await refresh(controller.signal); }
    catch { /* Keep existing content and retry on the next tick. */ }
    finally { pending = false; }
  }
  // 유휴 탭의 목록 API 부하를 줄이도록 30초 주기로 둔다. 탭 전환·가시성
  // 복귀 시에는 즉시 갱신하므로 체감 신선도는 유지된다.
  const timer = window.setInterval(() => void run(), 30000);
  const onVisible = () => { void run(); };
  document.addEventListener("visibilitychange", onVisible);
  return () => {
    controller.abort();
    clearInterval(timer);
    document.removeEventListener("visibilitychange", onVisible);
  };
}
