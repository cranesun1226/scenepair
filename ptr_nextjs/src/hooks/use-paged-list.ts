"use client";

import { useCallback, useEffect, useRef, useState } from "react";

type Page = { items: Array<{ id: string }>; next_cursor: string | null };

// 필터 변경 전 응답은 버리고, 더 보기 실패 시 이미 읽은 목록을 유지한다.
export function usePagedList<T extends Page>(fetchPage: (cursor?: string) => Promise<T>) {
  const request = useRef(0);
  const pending = useRef(false);
  const [data, setData] = useState<T | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [failedMore, setFailedMore] = useState(false);

  const reload = useCallback(async () => {
    const current = ++request.current;
    pending.current = true;
    setData(null);
    setLoading(true);
    setLoadingMore(false);
    setError(null);
    setFailedMore(false);
    try {
      const result = await fetchPage();
      if (current === request.current) setData(result);
    } catch (caught) {
      if (current === request.current) setError(caught);
    } finally {
      if (current === request.current) { pending.current = false; setLoading(false); }
    }
  }, [fetchPage]);

  useEffect(() => {
    void reload();
    return () => { request.current += 1; };
  }, [reload]);

  const loadMore = useCallback(async () => {
    if (pending.current || !data?.next_cursor) return;
    const current = request.current;
    pending.current = true;
    setLoadingMore(true);
    setError(null);
    setFailedMore(false);
    try {
      const result = await fetchPage(data.next_cursor);
      if (current === request.current) setData(previous => ({
        ...result,
        items: [...new Map([...(previous?.items ?? []), ...result.items].map(item => [item.id, item])).values()],
      }));
    } catch (caught) {
      if (current === request.current) { setError(caught); setFailedMore(true); }
    } finally {
      if (current === request.current) { pending.current = false; setLoadingMore(false); }
    }
  }, [data?.next_cursor, fetchPage]);

  return { data, loading, loadingMore, error, reload, loadMore, retry: failedMore ? loadMore : reload };
}
