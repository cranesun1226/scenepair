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
  const timer = window.setInterval(() => void run(), 15000);
  const onVisible = () => { void run(); };
  document.addEventListener("visibilitychange", onVisible);
  return () => {
    controller.abort();
    clearInterval(timer);
    document.removeEventListener("visibilitychange", onVisible);
  };
}
