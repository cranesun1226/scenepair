/** 기기별 고정 스레드 저장. 서버 동기화 없이 localStorage에만 둔다. */

export const PINNED_THREADS_KEY = "porturun:pinned-threads";

/** 저장값을 스레드 id 목록으로 읽는다. 불량값은 버린다. */
export function parsePinnedThreads(value: unknown): string[] {
  if (!Array.isArray(value)) return [];
  return value.filter((id): id is string => typeof id === "string" && /^offer:[0-9a-f-]{36}$/i.test(id));
}

/** 고정 목록을 읽는다. 차단·불량 환경은 빈 목록으로 둔다. */
export function readPinnedThreads(storage: Pick<Storage, "getItem">): string[] {
  try {
    const raw = storage.getItem(PINNED_THREADS_KEY);
    if (!raw) return [];
    return parsePinnedThreads(JSON.parse(raw));
  } catch {
    return [];
  }
}

/** 고정 목록을 쓴다. 실패해도 호출자에게 전파하지 않는다. */
export function writePinnedThreads(storage: Pick<Storage, "setItem">, ids: string[]): void {
  try {
    storage.setItem(PINNED_THREADS_KEY, JSON.stringify(ids));
  } catch {
    // 저장 차단 환경은 메모리 상태로만 유지한다.
  }
}

/** 고정 토글 순수 함수. */
export function togglePinnedThread(ids: string[], id: string): string[] {
  return ids.includes(id) ? ids.filter(known => known !== id) : [...ids, id];
}
