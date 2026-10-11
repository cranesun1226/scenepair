/** 기존 기기별 고정 스레드를 서버로 한 번 이전할 때 쓰는 저장 형식. */

export const PINNED_THREADS_KEY = "porturun:pinned-threads";

export function parsePinnedThreads(value: unknown): string[] {
  if (!Array.isArray(value)) return [];
  return value.filter(
    (id): id is string => typeof id === "string" && /^offer:[0-9a-f-]{36}$/i.test(id),
  );
}

export function readPinnedThreads(storage: Pick<Storage, "getItem">): string[] {
  try {
    const raw = storage.getItem(PINNED_THREADS_KEY);
    if (!raw) return [];
    return parsePinnedThreads(JSON.parse(raw));
  } catch {
    return [];
  }
}
