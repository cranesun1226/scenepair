/** 응답 캐시는 브라우저에서 명시한 세션 범위에만 적용한다. 서버 GET은 공유하지 않는다. */
export type ApiReadCache = {
  scope: string;
  maxAge: number;
  force?: boolean;
  priority?: RequestPriority;
};
type ApiRead = { response: Response; payload: unknown };
export function createApiReader(fetcher: typeof fetch) {
  const cached = new Map<string, { value: ApiRead; at: number }>();
  let generation = 0;
  const subscribers = new Set<() => void>();
  const cacheKey = (url: string, options: ApiReadCache) => JSON.stringify([options.scope, url]);
  function peek(url: string, options: ApiReadCache): ApiRead | undefined {
    const key = cacheKey(url, options);
    const entry = cached.get(key);
    if (!entry || Date.now() - entry.at >= options.maxAge) return;
    cached.delete(key);
    cached.set(key, entry);
    return entry.value;
  }
  const pending = new Map<
    string,
    { controller: AbortController; consumers: number; promise: Promise<ApiRead> }
  >();
  return {
    peek,
    subscribe(listener: () => void) {
      subscribers.add(listener);
      return () => {
        subscribers.delete(listener);
      };
    },
    invalidate() {
      generation++;
      cached.clear();
      for (const listener of subscribers) listener();
    },
    clear() {
      generation++;
      cached.clear();
      for (const request of pending.values()) request.controller.abort();
      pending.clear();
    },
    read(url: string, signal?: AbortSignal, options?: ApiReadCache): Promise<ApiRead> {
      if (signal?.aborted) return Promise.reject(new DOMException("Aborted", "AbortError"));
      const hit = options && !options.force ? peek(url, options) : undefined;
      if (hit) return Promise.resolve(hit);
      const key = options ? `${generation}:${cacheKey(url, options)}` : url;
      let request = pending.get(key);
      if (!request) {
        const controller = new AbortController();
        const startedGeneration = generation;
        const promise = fetcher(url, {
          credentials: "same-origin",
          cache: "no-store",
          priority: options?.priority,
          signal: controller.signal,
        }).then(async (response) => {
          const value = { response, payload: await response.json().catch(() => null) };
          if (
            options &&
            response.ok &&
            value.payload &&
            typeof value.payload === "object" &&
            !controller.signal.aborted &&
            startedGeneration === generation
          ) {
            cached.set(cacheKey(url, options), { value, at: Date.now() });
            while (cached.size > 48) cached.delete(cached.keys().next().value!);
          }
          return value;
        });
        request = { controller, consumers: 0, promise };
        pending.set(key, request);
        const current = request;
        void promise
          .finally(() => {
            if (pending.get(key) === current) pending.delete(key);
          })
          .catch(() => {});
      }
      request.consumers++;
      const current = request;
      return new Promise((resolve, reject) => {
        let settled = false;
        const finish = () => {
          if (settled) return false;
          settled = true;
          signal?.removeEventListener("abort", abort);
          if (--current.consumers === 0 && pending.get(key) === current) {
            pending.delete(key);
            current.controller.abort();
          }
          return true;
        };
        const abort = () => {
          if (finish()) reject(new DOMException("Aborted", "AbortError"));
        };
        signal?.addEventListener("abort", abort, { once: true });
        current.promise.then(
          (value) => {
            if (finish()) resolve(value);
          },
          (error) => {
            if (finish()) reject(error);
          },
        );
      });
    },
  };
}
const reader = createApiReader((...args) => fetch(...args));
export const clearApiReads = () => reader.clear();
export const invalidateApiCache = () => reader.invalidate();
export const subscribeApiCache = (listener: () => void) => reader.subscribe(listener);
export function peekApi<T>(url: string, options: ApiReadCache): T | undefined {
  if (typeof window !== "undefined") return reader.peek(url, options)?.payload as T | undefined;
}
export async function readApi(
  url: string,
  signal?: AbortSignal,
  options?: ApiReadCache,
): Promise<ApiRead> {
  if (typeof window !== "undefined") return reader.read(url, signal, options);
  const response = await fetch(url, { credentials: "same-origin", cache: "no-store", signal });
  return { response, payload: await response.json().catch(() => null) };
}
export function retryAfter(response: Response): number | undefined {
  const value = response.headers?.get("Retry-After");
  if (!value) return;
  const seconds = Number(value);
  const milliseconds = Number.isFinite(seconds) ? seconds * 1000 : Date.parse(value) - Date.now();
  return Number.isFinite(milliseconds) ? Math.max(0, milliseconds) : undefined;
}
