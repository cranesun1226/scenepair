export function retryDelay(error: unknown, failures: number, base: number) {
  const retryAfter = (error as { retryAfterMs?: number } | null)?.retryAfterMs;
  return Math.max(Math.min(30000, base * 2 ** Math.min(failures, 6)), retryAfter || 0);
}

/** SSE·폴링·가시성 복귀를 직렬화하고, 실행 중의 변경은 한 번 더 조회한다. */
export function startVisibleRefresh(
  refresh: (signal: AbortSignal) => Promise<void>,
  options: {
    interval: number | (() => number);
    initial?: boolean;
    onError?: (error: unknown) => void;
    onSuccess?: () => void;
  },
) {
  const interval = () =>
    typeof options.interval === "function" ? options.interval() : options.interval;
  let stopped = false;
  let controller: AbortController | undefined;
  let pending: Promise<void> | undefined;
  let dirty = false;
  let failures = 0;
  let delay = interval();
  let timer: ReturnType<typeof setTimeout> | undefined;
  const schedule = () => {
    clearTimeout(timer);
    if (!stopped && document.visibilityState === "visible")
      timer = setTimeout(() => {
        void request();
      }, delay);
  };
  const request = (): Promise<void> => {
    if (stopped || document.visibilityState !== "visible") return Promise.resolve();
    clearTimeout(timer);
    if (pending) {
      dirty = true;
      return pending;
    }
    controller = new AbortController();
    const signal = controller.signal;
    pending = (async () => {
      do {
        dirty = false;
        try {
          await refresh(signal);
          if (!signal.aborted) {
            failures = 0;
            delay = interval();
            options.onSuccess?.();
          }
        } catch (error) {
          if (!signal.aborted) {
            delay = retryDelay(error, ++failures, interval());
            options.onError?.(error);
          }
          dirty = false;
        }
      } while (dirty && !signal.aborted && !stopped && document.visibilityState === "visible");
    })().finally(() => {
      pending = undefined;
      controller = undefined;
      schedule();
    });
    return pending;
  };
  const onVisibility = () => {
    if (document.visibilityState !== "visible") {
      clearTimeout(timer);
      controller?.abort();
      dirty = false;
    } else if (pending) {
      void pending.then(() => request());
    } else void request();
  };
  document.addEventListener("visibilitychange", onVisibility);
  if (options.initial !== false) void request();
  else schedule();
  return {
    request,
    stop() {
      stopped = true;
      dirty = false;
      controller?.abort();
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVisibility);
    },
  };
}
