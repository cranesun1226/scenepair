"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { number } from "@/lib/creator-api";
import { countryLabel } from "@/lib/creator-labels";
import { directoryActionStarted, directoryExternalOpened } from "@/lib/directory-analytics";
import { youtubeChannelUrl } from "@/lib/external-links";
import { DISCOVERY_PARAM_KEYS, currentMarketParams, readMarketParams, serializeMarketParams, writeMarketParams, type MarketUrlState } from "@/lib/market-params";
import { matchingApi, type Campaign, type CreatorChannel, type Offer } from "@/lib/matching-api";
import { PPL_TYPES, cpvLabel, feeWonLabel } from "@/lib/matching-options";
import { creatorReputationLabel, validateProposalInput } from "@/lib/safety";
import { isOpenOfferRef } from "@/lib/thread-format";
import { FeeRangePicker, type FeeRange } from "./fee-range";
import { Chips, EmptyState, Modal, SectionHeader, Select } from "./ui";

const PAGE_SIZE = 20;
const ACTIVE_CAMPAIGNS = ["RECEIVED", "NEEDS_INFO", "SOURCING", "PROPOSED", "NEGOTIATING"];
const ORDERINGS = [
  { value: "updated", label: "최신 조건 순" },
  { value: "fee_asc", label: "보수 낮은 순" },
  { value: "fee_desc", label: "보수 높은 순" },
  { value: "cpv_asc", label: "예상 CPV 낮은 순" },
  { value: "cpv_desc", label: "예상 CPV 높은 순" },
];
const PARAM_KEYS = [...DISCOVERY_PARAM_KEYS, "hide"];

export function CreatorChannelList({ campaigns, csrf, onChanged, onOpenThread }: { campaigns: Campaign[]; csrf: string; onChanged: () => Promise<void>; onOpenThread: (id: string) => void }) {
  const sectionRef = useRef<HTMLElement>(null);
  const countRef = useRef<HTMLParagraphElement>(null);
  const pageTurnRef = useRef(false);
  const scrolledHighlight = useRef("");
  const [initial] = useState(() => typeof window === "undefined" ? null : readMarketParams(new URLSearchParams(window.location.search), ORDERINGS.map(item => item.value), "updated", PPL_TYPES.map(item => item.value)));
  const [keyword, setKeyword] = useState(initial?.keyword || "");
  const [appliedKeyword, setAppliedKeyword] = useState(initial?.keyword || "");
  const [feeFilter, setFeeFilter] = useState<FeeRange>({ min: initial?.min || "", max: initial?.max || "" });
  const [pplFilter, setPplFilter] = useState<string[]>(initial?.ppl || []);
  const [ordering, setOrdering] = useState(initial?.ordering || "updated");
  const [hideContacted, setHideContacted] = useState(initial?.hideContacted || false);
  const [campaignId, setCampaignId] = useState(initial?.campaign || "");
  const [offset, setOffset] = useState(((initial?.page || 1) - 1) * PAGE_SIZE);
  const [rows, setRows] = useState<CreatorChannel[]>([]);
  const [legacyRow, setLegacyRow] = useState<CreatorChannel | null>(null);
  const [highlightId, setHighlightId] = useState("");
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [retry, setRetry] = useState(0);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const [successOffer, setSuccessOffer] = useState("");
  const [selected, setSelected] = useState<CreatorChannel | null>(null);
  const [busy, setBusy] = useState(false);
  const [range, setRange] = useState<FeeRange>({ min: "", max: "" });
  const [proposeType, setProposeType] = useState("");
  const [note, setNote] = useState("");
  const proposable = useMemo(() => campaigns.filter(item => item.origin !== "PITCH" && item.mode === "DIRECT" && ACTIVE_CAMPAIGNS.includes(item.status)), [campaigns]);

  const reload = useCallback(async (signal?: AbortSignal) => {
    const params = new URLSearchParams({ limit: String(PAGE_SIZE), offset: String(offset), ordering });
    if (appliedKeyword.trim()) params.set("keyword", appliedKeyword.trim());
    if (feeFilter.min) params.set("fee_min", feeFilter.min);
    if (feeFilter.max) params.set("fee_max", feeFilter.max);
    for (const code of pplFilter) params.append("ppl_type", code);
    if (campaignId) params.set("campaign_id", campaignId);
    if (hideContacted) params.set("hide_contacted", "1");
    const result = await matchingApi<{ creators: CreatorChannel[]; total: number }>(`business/creator-channels/?${params}`, undefined, undefined, signal);
    if (signal?.aborted) return;
    setRows(result.creators); setTotal(result.total);
  }, [appliedKeyword, feeFilter, pplFilter, ordering, hideContacted, campaignId, offset]);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true); setError("");
    void reload(controller.signal).catch(e => { if (!controller.signal.aborted) setError((e as Error).message); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [reload, retry]);

  useEffect(() => {
    if (!proposable.some(item => item.id === campaignId)) setCampaignId(proposable[0]?.id || "");
  }, [proposable, campaignId]);

  const filterSync = useRef<{ filters: string; offset: number } | null>(null);
  useEffect(() => {
    const state: MarketUrlState = { keyword: appliedKeyword, ppl: pplFilter, min: feeFilter.min, max: feeFilter.max, ordering, hideContacted, page: Math.floor(offset / PAGE_SIZE) + 1, campaign: campaignId };
    const filters = serializeMarketParams(state, "updated", false, PARAM_KEYS);
    const previous = filterSync.current;
    filterSync.current = { filters, offset };
    const url = new URL(window.location.href);
    if (currentMarketParams(url.searchParams, PARAM_KEYS) === serializeMarketParams(state, "updated", true, PARAM_KEYS)) return;
    writeMarketParams(url, state, "updated", PARAM_KEYS);
    if (previous && previous.filters === filters && previous.offset !== offset) window.history.pushState(null, "", url);
    else window.history.replaceState(null, "", url);
  }, [appliedKeyword, pplFilter, feeFilter, ordering, hideContacted, campaignId, offset]);

  useEffect(() => {
    const sync = () => {
      const state = readMarketParams(new URLSearchParams(window.location.search), ORDERINGS.map(item => item.value), "updated", PPL_TYPES.map(item => item.value));
      setKeyword(state.keyword); setAppliedKeyword(state.keyword);
      setPplFilter(previous => JSON.stringify(previous) === JSON.stringify(state.ppl) ? previous : state.ppl);
      setFeeFilter(previous => previous.min === state.min && previous.max === state.max ? previous : { min: state.min, max: state.max });
      setOrdering(state.ordering); setHideContacted(state.hideContacted); setCampaignId(state.campaign); setOffset((state.page - 1) * PAGE_SIZE);
    };
    window.addEventListener("popstate", sync);
    return () => window.removeEventListener("popstate", sync);
  }, []);

  useEffect(() => {
    if (!loading && pageTurnRef.current) { pageTurnRef.current = false; countRef.current?.focus({ preventScroll: true }); }
  }, [loading]);

  useEffect(() => {
    if (!highlightId || loading || scrolledHighlight.current === highlightId) return;
    const frame = requestAnimationFrame(() => {
      const card = [...(sectionRef.current?.querySelectorAll<HTMLElement>(".directory-card") || [])]
        .find(item => item.dataset.marketKey === highlightId);
      if (card) { card.scrollIntoView({ block: "center" }); scrolledHighlight.current = highlightId; }
    });
    return () => cancelAnimationFrame(frame);
  }, [highlightId, loading, rows, legacyRow]);

  useEffect(() => {
    const legacy = new URL(window.location.href).searchParams.get("creator");
    if (!legacy) return;
    const id = legacy.split(":")[0];
    if (!id) return;
    const controller = new AbortController();
    const params = new URLSearchParams();
    if (campaignId) params.set("campaign_id", campaignId);
    void matchingApi<{ creator: CreatorChannel }>(`business/creators/${encodeURIComponent(id)}/?${params}`, undefined, undefined, controller.signal)
      .then(result => {
        if (controller.signal.aborted) return;
        setLegacyRow({ ...result.creator, avg_views_at: result.creator.avg_views_at || null });
        setHighlightId(id);
        const url = new URL(window.location.href); url.searchParams.delete("creator"); window.history.replaceState(null, "", url);
      })
      .catch(() => {
        if (controller.signal.aborted) return;
        setError("이전 인플루언서 링크를 찾지 못했습니다. 목록에서 다시 검색해 주세요.");
        const url = new URL(window.location.href); url.searchParams.delete("creator"); window.history.replaceState(null, "", url);
      });
    return () => controller.abort();
  }, [campaignId]);

  function resetPage() { setOffset(0); setLegacyRow(null); setHighlightId(""); }
  function goPage(next: number) { pageTurnRef.current = true; setOffset(Math.max(0, next)); sectionRef.current?.scrollIntoView({ block: "start" }); }
  function openProposal(row: CreatorChannel) {
    setSelected(row); setRange({ min: "", max: "" }); setNote("");
    const desired = campaigns.find(item => item.id === campaignId)?.desired_ppl_type;
    setProposeType(row.prices.find(item => item.ppl_type === desired)?.ppl_type || row.prices[0]?.ppl_type || "");
    setError(""); directoryActionStarted("propose");
  }

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (!selected || busy) return;
    const feeMin = range.min === "" ? NaN : Number(range.min);
    const feeMax = range.max === "" ? null : Number(range.max);
    const invalid = validateProposalInput({ feeMin, feeMax, note });
    if (invalid || !campaignId || !proposeType) { setError(invalid || "제안할 캠페인과 PPL 유형을 선택해 주세요."); return; }
    setBusy(true); setError(""); setSuccess("");
    try {
      const result = await matchingApi<{ offer: Offer }>("business/offers/propose/", csrf, {
        campaign_id: campaignId, channel_id: selected.channel_id, proposed_fee_min: feeMin,
        proposed_fee_max: feeMax, ppl_type: proposeType, business_note: note.trim(),
      });
      setSelected(null); setSuccess("인플루언서에게 직접 제안을 보냈습니다. 응답이 오면 채팅에서 이어서 협의합니다.");
      setSuccessOffer(result.offer.id); await Promise.allSettled([reload(), onChanged()]);
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  const visible = legacyRow && !rows.some(row => row.channel_id === legacyRow.channel_id) ? [legacyRow, ...rows] : rows;
  return <section ref={sectionRef} className="creator-market directory" aria-label="탐색">
    <SectionHeader title="인플루언서 탐색" description="채널의 협업 조건을 비교하고, 채널 이름을 누르면 YouTube에서 확인할 수 있습니다." />
    <form className="market-filters" role="search" aria-label="검색 조건" onSubmit={event => { event.preventDefault(); setAppliedKeyword(keyword); resetPage(); }}>
      <div className="market-keyword-search"><label className="filter-keyword">검색<input value={keyword} maxLength={120} onChange={event => setKeyword(event.target.value)} placeholder="채널명" /></label><button className="button quiet" type="submit">검색</button></div>
      <details className="market-filter-options"><summary className="button quiet">필터{pplFilter.length + Number(!!feeFilter.min || !!feeFilter.max) + Number(hideContacted) ? ` · ${pplFilter.length + Number(!!feeFilter.min || !!feeFilter.max) + Number(hideContacted)}개 적용` : ""}</summary>
        <div className="market-filter-body"><div className="chip-field"><Chips label="PPL 유형" options={PPL_TYPES} values={pplFilter} onChange={value => { setPplFilter(value); resetPage(); }} />{pplFilter.length ? <button type="button" className="inline-action" onClick={() => { setPplFilter([]); resetPage(); }}>전체</button> : null}</div>
          <FeeRangePicker label="희망 보수" value={feeFilter} resetLabel="전체" onChange={value => { setFeeFilter(value); resetPage(); }} />
          <label className="consent"><input type="checkbox" className="check" checked={hideContacted} onChange={event => { setHideContacted(event.target.checked); resetPage(); }} /><span>제안 진행 중 제외</span></label>
        </div></details>
      <Select id="discovery-ordering" label="정렬" value={ordering} onChange={value => { setOrdering(value); resetPage(); }} options={ORDERINGS} />
      {proposable.length > 1 ? <Select id="discovery-campaign" label="제안 기준 캠페인" value={campaignId} onChange={value => { setCampaignId(value); resetPage(); }} options={proposable.map(item => ({ value: item.id, label: item.title || item.brand }))} /> : null}
    </form>
    {error && !selected ? <div role="alert" className="notice">{error}</div> : null}
    {success ? <div role="status" className="success-notice notice-action"><span>{success}</span>{successOffer ? <button className="button primary" type="button" onClick={() => onOpenThread(`offer:${successOffer}`)}>채팅에서 이어하기</button> : null}</div> : null}
    {!visible.length && loading ? <p role="status">인플루언서를 불러오고 있습니다…</p> : visible.length ? <div className={`market-list directory-list${loading ? " is-updating" : ""}`} role="group" aria-label="협업 가능 인플루언서 목록" aria-busy={loading || undefined}>
      {loading ? <p role="status" className="small-muted">목록을 갱신하고 있습니다…</p> : null}
      <p className="small-muted" ref={countRef} tabIndex={-1}>인플루언서 {number(total)}명{legacyRow && !rows.some(row => row.channel_id === legacyRow.channel_id) ? " · 이전 링크의 채널 표시 중" : ""}</p>
      {visible.map(row => {
        const url = youtubeChannelUrl(row.youtube_id);
        const proposal = row.my_proposal;
        return <article key={row.channel_id} className={`directory-card${highlightId === row.channel_id ? " directory-card--highlight" : ""}`} data-market-key={row.channel_id}>
          <div className="directory-card-head"><div className="directory-identity">{row.thumbnail ? <img className="channel-thumbnail market-row-thumb" src={row.thumbnail} alt="" width={48} height={48} loading="lazy" decoding="async" /> : null}<div><h3>{url ? <a href={url} target="_blank" rel="noopener noreferrer" onClick={() => directoryExternalOpened("creator")}>{row.title} <span aria-hidden="true">↗</span></a> : row.title}</h3><p className="small-muted">{row.country ? countryLabel(row.country) : "국가 미설정"} · 구독자 {row.subscriber_count == null ? "비공개" : `${number(row.subscriber_count)}명`} · 영상 {number(row.video_count)}개</p></div></div><span className="directory-card-context">{creatorReputationLabel(row.reputation)}</span></div>
          <p className="directory-card-stats">누적 조회수 {number(row.view_count)}회 · 최근 영상 평균 {row.avg_views == null ? "집계 전" : `${number(row.avg_views)}회`}{row.avg_views_at ? ` · ${new Date(row.avg_views_at).toLocaleDateString("ko-KR")} 기준` : ""}</p>
          <ul className="directory-prices">{row.prices.map(price => <li key={price.ppl_type}><strong>{price.ppl_type_label}</strong><span>{feeWonLabel(price.price)}</span><small>{price.cpv == null ? "CPV 산정 전" : `예상 CPV ${cpvLabel(price.cpv)}`}</small></li>)}</ul>
          <div className="directory-card-actions">{isOpenOfferRef(proposal) ? <><span className="small-muted">제안 상태: {proposal!.status_label}</span><button className="button quiet" type="button" onClick={() => onOpenThread(`offer:${proposal!.offer_id}`)}>채팅에서 이어하기</button></> : proposable.length ? <button className="button primary" type="button" onClick={() => openProposal(row)}>제안하기</button> : <span className="small-muted">제안하려면 먼저 내 의뢰에서 캠페인을 만들어 주세요.</span>}</div>
        </article>;
      })}
      <nav className="market-pagination" aria-label="탐색 페이지"><button className="button quiet" disabled={offset === 0 || busy} onClick={() => goPage(offset - PAGE_SIZE)}>이전</button><span>{Math.floor(offset / PAGE_SIZE) + 1} / {Math.max(1, Math.ceil(total / PAGE_SIZE))}</span><button className="button quiet" disabled={offset + PAGE_SIZE >= total || busy} onClick={() => goPage(offset + PAGE_SIZE)}>다음</button></nav>
      <p className="small-muted">예상 CPV는 확정가를 최근 영상 평균 조회수로 나눈 참고값이며 광고 성과를 보장하지 않습니다.</p>
    </div> : error ? <div className="failure-state" role="alert"><h2>목록을 불러오지 못했습니다</h2><button className="button primary" onClick={() => setRetry(value => value + 1)}>다시 불러오기</button></div> : <EmptyState title="조건에 맞는 인플루언서가 없습니다" actions={offset > 0 ? <button className="button quiet" onClick={() => goPage(0)}>첫 페이지로</button> : undefined} />}
    {selected ? <Modal title={`${selected.title}에게 제안하기`} onClose={() => { if (!busy) { setSelected(null); setError(""); } }}>
      {error ? <p role="alert" className="notice">{error}</p> : null}
      <form className="matching-form" onSubmit={submit}><Select id="discovery-propose-campaign" label="제안 캠페인" value={campaignId} disabled={busy} onChange={setCampaignId} options={proposable.map(item => ({ value: item.id, label: item.title || item.brand }))} /><Select id="discovery-propose-type" label="관심 PPL 유형" value={proposeType} disabled={busy} onChange={setProposeType} options={selected.prices.map(item => ({ value: item.ppl_type, label: `${item.ppl_type_label} · ${feeWonLabel(item.price)}` }))} /><FeeRangePicker label="제안 보수 범위" value={range} onChange={setRange} disabled={busy} /><label>제안 메시지<textarea required maxLength={5000} value={note} onChange={event => setNote(event.target.value)} placeholder="캠페인 소개·협업 조건·일정 안내" /></label><p className="action-consent">제안하면 {selected.title}에게 캠페인 조건과 제안 메시지가 전달됩니다.</p><div className="form-actions"><button className="button primary" type="submit" disabled={busy}>{busy ? "제안 중…" : "제안하기"}</button></div></form>
    </Modal> : null}
  </section>;
}
