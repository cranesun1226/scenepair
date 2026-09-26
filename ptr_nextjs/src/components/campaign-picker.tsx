"use client";

import { useEffect, useId, useRef, useState } from "react";
import { matchingApi } from "@/lib/matching-api";
import { AnchoredPopover } from "./anchored-popover";

export type CampaignOption = { id: string; title: string; brand: string; status_label: string; audience: string };
type Result = { campaigns: CampaignOption[]; selected: CampaignOption | null; total: number };
const PAGE_SIZE = 20;

export function CampaignPicker({ value, onChange, onSelected, label = "문의 캠페인", disabled = false }: { value: string; onChange: (id: string) => void; onSelected: (item: CampaignOption | null) => void; label?: string; disabled?: boolean }) {
  const [open, setOpen] = useState(false);
  const [keyword, setKeyword] = useState("");
  const [page, setPage] = useState(0);
  const [selected, setSelected] = useState<CampaignOption | null>(null);
  const [data, setData] = useState<Result>();
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  const trigger = useRef<HTMLButtonElement>(null);
  const callback = useRef(onSelected); callback.current = onSelected;
  const id = useId();
  useEffect(() => {
    const controller = new AbortController();
    if (!open && !value) { setSelected(null); callback.current(null); return; }
    setLoading(true); setError("");
    const timer = setTimeout(() => {
      const params = new URLSearchParams({ keyword, limit: String(PAGE_SIZE), offset: String(page * PAGE_SIZE) });
      if (value) params.set("selected", value);
      void matchingApi<Result>(`business/campaigns/options/?${params}`, undefined, undefined, controller.signal).then(result => {
        if (controller.signal.aborted) return;
        setData(result); setSelected(result.selected); callback.current(result.selected);
      }).catch(e => { if (!controller.signal.aborted) setError(e.message); }).finally(() => { if (!controller.signal.aborted) setLoading(false); });
    }, 200);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [open, value, keyword, page, retry]);
  function choose(item: CampaignOption | null) { setSelected(item); callback.current(item); onChange(item?.id || ""); setOpen(false); trigger.current?.focus(); }
  return <div className="campaign-picker">
    <span id={`${id}-label`} className="select-label">{label}</span>
    <button ref={trigger} type="button" className="select-trigger" disabled={disabled} aria-labelledby={`${id}-label ${id}-value`} aria-haspopup="dialog" aria-expanded={open} aria-controls={open ? id : undefined} onClick={() => setOpen(previous => !previous)}><span id={`${id}-value`} className="select-value">{value ? selected?.title || selected?.brand || "선택한 캠페인" : "캠페인 없이 문의"}</span><span className="disclosure-caret" aria-hidden="true">⌄</span></button>
    {open ? <AnchoredPopover anchor={trigger} width={360} onDismiss={() => setOpen(false)} className="campaign-options" role="dialog" id={id} labelledBy={`${id}-heading`}>
      <h3 id={`${id}-heading`} className="sr-only">문의 캠페인 선택</h3>
      <input autoFocus type="search" aria-label="캠페인 검색" placeholder="캠페인·브랜드 검색" maxLength={120} value={keyword} onChange={event => { setKeyword(event.target.value); setPage(0); }} />
      <button className={`campaign-option${!value ? " selected" : ""}`} type="button" onClick={() => choose(null)}>캠페인 없이 문의<small>광고주 일반 문의</small></button>
      {error ? <p role="alert">{error} <button className="inline-action" type="button" onClick={() => setRetry(previous => previous + 1)}>다시 불러오기</button></p> : null}
      <div aria-busy={loading}>{data?.campaigns.map(item => <button type="button" key={item.id} className={`campaign-option${value === item.id ? " selected" : ""}`} disabled={loading} onClick={() => choose(item)}><strong>{item.title || item.brand}</strong><small>{item.brand} · {item.status_label}</small></button>)}</div>
      {loading ? <p role="status" className="small-muted">불러오는 중…</p> : data && !data.campaigns.length ? <p className="small-muted">진행 중인 캠페인이 없습니다.</p> : null}
      {data && data.total > PAGE_SIZE ? <nav className="campaign-pagination" aria-label="캠페인 페이지"><button type="button" className="button quiet" disabled={loading || !page} onClick={() => setPage(previous => previous - 1)}>이전</button><span>{page + 1} / {Math.ceil(data.total / PAGE_SIZE)}</span><button type="button" className="button quiet" disabled={loading || (page + 1) * PAGE_SIZE >= data.total} onClick={() => setPage(previous => previous + 1)}>다음</button></nav> : null}
    </AnchoredPopover> : null}
  </div>;
}
