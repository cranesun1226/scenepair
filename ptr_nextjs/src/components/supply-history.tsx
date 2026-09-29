"use client";
import { useState } from "react";
import { matchingApi } from "@/lib/matching-api";
import { timestamp } from "@/lib/creator-api";
type Supply = { id: string; order_id: string; channel_id: string; starts_at: string; expires_at: string; purchase_version: string; terms_version: string };
export function SupplyHistory() {
  const [rows, setRows] = useState<Supply[]>([]);
  const [offset, setOffset] = useState<number | null>(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function load() {
    if (busy || offset === null) return;
    setBusy(true);
    try { const data = await matchingApi<{supplies: Supply[]; next_offset: number | null}>(`account/supply-purchases/?offset=${offset}`); setRows(old => [...old,...data.supplies]); setOffset(data.next_offset); }
    catch(e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }
  return <details onToggle={e => { if (e.currentTarget.open && !rows.length && offset === 0) void load(); }}><summary>이용권 공급 증빙</summary><ul className="credit-history">{rows.map(r => <li key={r.id}><span>채널 {r.channel_id}<small>원주문 {r.order_id} · 1크레딧(1,000원)</small><small>{timestamp(r.starts_at)} ~ {timestamp(r.expires_at)}</small></span><a href={`/api/legal/documents/purchase/${r.purchase_version}/`} target="_blank" rel="noreferrer">구매조건 {r.purchase_version}</a></li>)}</ul>{offset !== null ? <button className="button quiet" disabled={busy} onClick={() => void load()}>내역 더 보기</button> : null}{error ? <p role="alert">{error}</p> : null}</details>;
}
