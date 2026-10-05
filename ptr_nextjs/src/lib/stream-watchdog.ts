/** 열린 SSE가 조용히 멈춰도 짧은 폴링과 재접속으로 복구한다. */
export function startStreamWatchdog(onStale: () => void, timeout = 15000) {
  let timer: ReturnType<typeof setTimeout> | undefined;
  let stopped = false;
  const clear = () => {
    clearTimeout(timer);
    timer = undefined;
  };
  return {
    touch() {
      clear();
      if (!stopped)
        timer = setTimeout(() => {
          timer = undefined;
          if (!stopped) onStale();
        }, timeout);
    },
    clear,
    stop() {
      stopped = true;
      clear();
    },
  };
}
