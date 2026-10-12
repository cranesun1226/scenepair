/** At most one speculative request. Demand reads can cancel unrelated speculation. */
export function createDiscoveryPrefetcher() {
  let active: { key: string; controller: AbortController } | undefined;
  return {
    start(key: string, load: (signal: AbortSignal) => Promise<unknown>) {
      if (active) return false;
      const request = { key, controller: new AbortController() };
      active = request;
      void Promise.resolve()
        .then(() => load(request.controller.signal))
        .catch(() => {})
        .finally(() => {
          if (active === request) active = undefined;
        });
      return true;
    },
    cancelExcept(key: string) {
      if (active && active.key !== key) {
        active.controller.abort();
        active = undefined;
      }
    },
  };
}
