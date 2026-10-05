/** 같은 시점의 GET만 공유한다. 응답 캐시나 사용자 간 서버 공유는 하지 않는다. */
type ApiRead = { response: Response; payload: unknown };
export function createApiReader(fetcher: typeof fetch) {
  const pending = new Map<
    string,
    { controller: AbortController; consumers: number; promise: Promise<ApiRead> }
  >();
  return {
    clear() {
      for (const request of pending.values()) request.controller.abort();
      pending.clear();
    },
    read(url: string, signal?: AbortSignal): Promise<ApiRead> {
      if (signal?.aborted) return Promise.reject(new DOMException("Aborted", "AbortError"));
      let request = pending.get(url);
      if (!request) {
        const controller = new AbortController();
        const promise = fetcher(url, {
          credentials: "same-origin",
          cache: "no-store",
          signal: controller.signal,
        }).then(async (response) => ({
          response,
          payload: await response.json().catch(() => null),
        }));
        request = { controller, consumers: 0, promise };
        pending.set(url, request);
        const current = request;
        void promise
          .finally(() => {
            if (pending.get(url) === current) pending.delete(url);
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
          if (--current.consumers === 0 && pending.get(url) === current) {
            pending.delete(url);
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
export async function readApi(url: string, signal?: AbortSignal): Promise<ApiRead> {
  if (typeof window !== "undefined") return reader.read(url, signal);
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
