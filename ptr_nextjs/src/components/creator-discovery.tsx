"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { number } from "@/lib/creator-api";
import { isKeyboardActivation } from "@/lib/focus-origin";
import { createSkipFirstRun } from "@/lib/skip-first-run";
import { countryLabel } from "@/lib/creator-labels";
import { DISCOVERY_PARAM_KEYS, currentMarketParams, readMarketParams, serializeMarketParams, writeMarketParams, type MarketUrlState } from "@/lib/market-params";
import { matchingApi, type BusinessCreator, type BusinessCreatorDetail, type Campaign, type Offer } from "@/lib/matching-api";
import { PPL_TYPES, cpvLabel, feeWonLabel } from "@/lib/matching-options";
import { creatorReputationLabel, validateProposalInput } from "@/lib/safety";
import { isOpenOfferRef } from "@/lib/thread-format";
import { FeeRangePicker, type FeeRange } from "./fee-range";
import { useDetailUrl } from "./use-url-tab";
import { Badge, Chips, EmptyState, SectionHeader, Select } from "./ui";

const ACTIVE_CAMPAIGNS = ["RECEIVED", "NEEDS_INFO", "SOURCING", "PROPOSED", "NEGOTIATING"];
const PAGE_SIZE = 20;

const DISCOVERY_ORDERINGS = [
  { value: "updated", label: "최신 조건 순" },
  { value: "fee_asc", label: "보수 낮은 순" },
  { value: "cpv_asc", label: "예상 CPV 낮은 순" },
  { value: "cpv_desc", label: "예상 CPV 높은 순" },
  { value: "subscribers_desc", label: "구독자 많은 순" },
];

function rowKey(row: BusinessCreator) {
  return `${row.channel_id}:${row.ppl_type}`;
}

function isOpenProposal(ref: BusinessCreator["my_proposal"]) {
  return isOpenOfferRef(ref);
}

export function CreatorDiscovery({ campaigns, csrf, onChanged, onOpenThread }: { campaigns: Campaign[]; csrf: string; onChanged: () => Promise<void>; onOpenThread: (id: string) => void }) {
  const sectionRef = useRef<HTMLElement>(null);
  const countRef = useRef<HTMLParagraphElement>(null);
  const pageTurnRef = useRef(false);
  const toggleFocusTarget = useRef<string | null>(null);
  const [shouldToggleScroll] = useState(createSkipFirstRun);
  const [initialParams] = useState(() => typeof window === "undefined" ? null : readMarketParams(new URLSearchParams(window.location.search), DISCOVERY_ORDERINGS.map(option => option.value), "updated", PPL_TYPES.map(item => item.value)));
  const [keyword, setKeyword] = useState(initialParams?.keyword || "");
  const [appliedKeyword, setAppliedKeyword] = useState(initialParams?.keyword || "");
  const [feeFilter, setFeeFilter] = useState<FeeRange>({ min: initialParams?.min || "", max: initialParams?.max || "" });
  const [pplFilter, setPplFilter] = useState<string[]>(initialParams?.ppl || []);
  const [ordering, setOrdering] = useState(initialParams?.ordering || "updated");
  const [campaignId, setCampaignId] = useState(initialParams?.campaign || "");
  const [offset, setOffset] = useState(((initialParams?.page || 1) - 1) * PAGE_SIZE);
  const { selected, setSelected, detailOpen, setDetailOpen, closeDetailView } = useDetailUrl("creator");
  const [retry, setRetry] = useState(0);
  const [creators, setCreators] = useState<BusinessCreator[]>([]);
  const [total, setTotal] = useState(0);
  const [detailResult, setDetailResult] = useState<{ campaignId: string; creator: BusinessCreatorDetail } | null>(null);
  const [detailError, setDetailError] = useState("");
  const [detailRetry, setDetailRetry] = useState(0);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const [successOffer, setSuccessOffer] = useState("");
  const [range, setRange] = useState<FeeRange>({ min: "", max: "" });
  const [proposeType, setProposeType] = useState("");
  const [note, setNote] = useState("");

  const proposable = useMemo(() => campaigns.filter(campaign => campaign.origin !== "PITCH" && campaign.mode === "DIRECT" && ACTIVE_CAMPAIGNS.includes(campaign.status)), [campaigns]);

  const reload = useCallback(async (signal?: AbortSignal) => {
    const params = new URLSearchParams({ limit: String(PAGE_SIZE), offset: String(offset), ordering });
    if (appliedKeyword.trim()) params.set("keyword", appliedKeyword.trim());
    if (feeFilter.min !== "") params.set("fee_min", feeFilter.min);
    if (feeFilter.max !== "") params.set("fee_max", feeFilter.max);
    for (const code of pplFilter) params.append("ppl_type", code);
    if (campaignId) params.set("campaign_id", campaignId);
    const data = await matchingApi<{ creators: BusinessCreator[]; total: number }>(`business/creators/?${params}`, undefined, undefined, signal);
    if (signal?.aborted) return;
    setCreators(data.creators);
    setTotal(data.total);
  }, [appliedKeyword, feeFilter, pplFilter, ordering, campaignId, offset]);

  function resetPage() {
    toggleFocusTarget.current = null; setOffset(0); setDetailOpen(false);
  }

  /** 페이지 이동은 목록 상단에서 시작한다. 건수 포커스는 로딩 완료 후 잡는다. */
  function goPage(next: number) {
    pageTurnRef.current = true;
    setOffset(Math.max(0, next));
    sectionRef.current?.scrollIntoView({ block: "start" });
  }

  // 필터·페이지를 URL과 동기화한다. 필터 변경은 replace, 페이지 단독 이동은 push.
  const filterSyncRef = useRef<{ filters: string; offset: number } | null>(null);
  useEffect(() => {
    const state: MarketUrlState = { keyword: appliedKeyword, ppl: pplFilter, min: feeFilter.min, max: feeFilter.max, ordering, hideContacted: false, page: Math.floor(offset / PAGE_SIZE) + 1, campaign: campaignId };
    const filters = serializeMarketParams(state, "updated", false, DISCOVERY_PARAM_KEYS);
    const prev = filterSyncRef.current;
    filterSyncRef.current = { filters, offset };
    const url = new URL(window.location.href);
    if (currentMarketParams(url.searchParams, DISCOVERY_PARAM_KEYS) === serializeMarketParams(state, "updated", true, DISCOVERY_PARAM_KEYS)) return;
    writeMarketParams(url, state, "updated", DISCOVERY_PARAM_KEYS);
    if (prev !== null && prev.filters === filters && prev.offset !== offset) window.history.pushState(null, "", url);
    else window.history.replaceState(null, "", url);
  }, [appliedKeyword, pplFilter, feeFilter, ordering, campaignId, offset]);

  useEffect(() => {
    const sync = () => {
      const params = readMarketParams(new URLSearchParams(window.location.search), DISCOVERY_ORDERINGS.map(option => option.value), "updated", PPL_TYPES.map(item => item.value));
      setKeyword(params.keyword); setAppliedKeyword(params.keyword);
      // 같은 값의 새 배열·객체는 리렌더·재조회를 일으키므로 건너뛴다.
      setPplFilter(previous => JSON.stringify(previous) === JSON.stringify(params.ppl) ? previous : params.ppl);
      setFeeFilter(previous => previous.min === params.min && previous.max === params.max ? previous : { min: params.min, max: params.max });
      setOrdering(params.ordering);
      setCampaignId(params.campaign);
      setOffset((params.page - 1) * PAGE_SIZE);
    };
    window.addEventListener("popstate", sync);
    return () => window.removeEventListener("popstate", sync);
  }, []);

  useEffect(() => {
    if (loading || detailOpen || !pageTurnRef.current) return;
    pageTurnRef.current = false;
    countRef.current?.focus({ preventScroll: true });
  }, [loading, detailOpen]);

  function pick(row: BusinessCreator, detail: number) {
    toggleFocusTarget.current = isKeyboardActivation(detail) ? ".market-detail .market-back" : null;
    setSelected(rowKey(row)); setDetailOpen(true); setError(""); setSuccess(""); setSuccessOffer("");
  }

  function closeDetail(detail: number) {
    toggleFocusTarget.current = isKeyboardActivation(detail) ? `.market-item[data-market-key="${CSS.escape(selected)}"]` : null;
    closeDetailView();
  }

  useEffect(() => {
    const controller = new AbortController();
    // 갱신 중에는 기존 목록을 유지한다. 첫 로딩 때만 목록이 빈다.
    setLoading(true); setError(""); setSuccess("");
    void reload(controller.signal)
      .catch(e => { if (!controller.signal.aborted) setError((e as Error).message); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [reload, retry]);

  const current = creators.find(row => rowKey(row) === selected) || null;
  /** 공유 URL로 열린 행이 현재 목록에 없어도 채널 ID로 상세를 직접 조회한다. */
  const detailChannelId = current?.channel_id || selected.split(":")[0] || "";
  const selectedPpl = current?.ppl_type || selected.split(":")[1] || "";
  const detail = detailResult?.campaignId === campaignId && detailResult.creator.channel_id === detailChannelId ? detailResult.creator : null;

  useEffect(() => {
    setDetailResult(null); setDetailError("");
    if (!detailOpen || !detailChannelId) return;
    const controller = new AbortController();
    const params = new URLSearchParams();
    if (campaignId) params.set("campaign_id", campaignId);
    void matchingApi<{ creator: BusinessCreatorDetail }>(`business/creators/${detailChannelId}/?${params}`, undefined, undefined, controller.signal)
      .then(data => { if (!controller.signal.aborted) setDetailResult({ campaignId, creator: data.creator }); })
      .catch(e => { if (!controller.signal.aborted) setDetailError((e as Error).message); });
    return () => controller.abort();
  }, [detailOpen, detailChannelId, campaignId, detailRetry]);

  useEffect(() => {
    setRange({ min: "", max: "" }); setNote("");
    const desired = campaigns.find(campaign => campaign.id === campaignId)?.desired_ppl_type;
    const rowType = current?.ppl_type || selected.split(":")[1] || "";
    setProposeType(desired && desired === rowType ? desired : rowType);
  }, [selected, campaignId]);

  useEffect(() => {
    const target = toggleFocusTarget.current;
    toggleFocusTarget.current = null;
    // 마운트 때는 탭 전환의 최상단 스크롤을 유지하고 목록·상세 전환 때만 스크롤한다.
    if (!shouldToggleScroll()) return;
    sectionRef.current?.scrollIntoView({ block: "start" });
    // 사라지는 버튼에 갇힌 키보드 포커스만 보이는 대상으로 옮긴다.
    if (target) sectionRef.current?.querySelector<HTMLElement>(target)?.focus({ preventScroll: true });
  }, [detailOpen, selected, shouldToggleScroll]);

  useEffect(() => {
    if (!proposable.some(campaign => campaign.id === campaignId)) {
      setCampaignId(proposable[0]?.id || "");
    }
  }, [campaigns, campaignId, proposable]);

  const proposal = detail?.my_proposal ?? current?.my_proposal ?? null;
  const proposed = isOpenProposal(proposal);
  const detailBadge = current?.ppl_type_label
    ?? detail?.prices.find(price => price.ppl_type === selectedPpl)?.ppl_type_label
    ?? detail?.prices[0]?.ppl_type_label
    ?? "";

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    const channel = current?.channel_id || detail?.channel_id;
    if (!channel || !detail || busy) return;
    const feeMin = range.min === "" ? NaN : Number(range.min);
    const feeMax = range.max === "" ? null : Number(range.max);
    const invalid = validateProposalInput({ feeMin, feeMax, note });
    if (invalid || !campaignId) { setError(invalid || "제안할 캠페인을 선택해 주세요."); return; }
    setBusy(true); setError(""); setSuccess("");
    try {
      const result = await matchingApi<{ offer: Offer }>("business/offers/propose/", csrf, {
        campaign_id: campaignId,
        channel_id: channel,
        proposed_fee_min: feeMin,
        proposed_fee_max: feeMax,
        ppl_type: proposeType || selectedPpl,
        business_note: note.trim(),
      });
      setRange({ min: "", max: "" }); setNote("");
      setSuccess("인플루언서에게 직접 제안을 보냈습니다. 응답이 오면 채팅에서 이어서 협의합니다.");
      setSuccessOffer(result.offer.id);
      await reload();
      setDetailRetry(previous => previous + 1);
      await onChanged();
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  return <section ref={sectionRef} className={`creator-market${detailOpen ? " market-detail-open" : ""}`} aria-label="탐색">
    {error ? <div role="alert" className="notice">{error}</div> : null}
    {success ? <div role="status" className="success-notice notice-action"><span>{success}</span>{successOffer ? <button className="button primary" type="button" onClick={() => onOpenThread(`offer:${successOffer}`)}>채팅에서 이어하기</button> : null}</div> : null}
    {!detailOpen ? <SectionHeader title="인플루언서 탐색" /> : null}
    <form className="market-filters" hidden={detailOpen} role="search" aria-label="검색 조건" onSubmit={event => { event.preventDefault(); setAppliedKeyword(keyword); resetPage(); }}>
      <div className="market-keyword-search"><label className="filter-keyword">검색<input value={keyword} disabled={busy} maxLength={120} onChange={e => setKeyword(e.target.value)} placeholder="채널명" /></label><button className="button quiet" type="submit" disabled={busy}>검색</button></div>
      <details className="market-filter-options">
        <summary className="button quiet">필터{(pplFilter.length + Number(feeFilter.min !== "" || feeFilter.max !== "")) > 0 ? ` · ${pplFilter.length + Number(feeFilter.min !== "" || feeFilter.max !== "")}개 적용` : ""}</summary>
        <div className="market-filter-body">
      <div className="chip-field">
        <Chips label="PPL 유형" options={PPL_TYPES} values={pplFilter} disabled={busy} onChange={value => { setPplFilter(value); resetPage(); }} />
        {pplFilter.length ? <button type="button" className="inline-action" disabled={busy} onClick={() => { setPplFilter([]); resetPage(); }}>전체</button> : null}
      </div>
      <FeeRangePicker label="희망 보수" value={feeFilter} disabled={busy} resetLabel="전체" onChange={value => { setFeeFilter(value); resetPage(); }} />
        </div>
      </details>
      <Select id="discovery-ordering" label="정렬" value={ordering} disabled={busy} onChange={value => { setOrdering(value); resetPage(); }} options={DISCOVERY_ORDERINGS} />
    </form>
    {!creators.length && loading ? <p role="status">인플루언서를 불러오고 있습니다…</p> : detailOpen ? <>
      {!detail ? <article className="matching-card market-detail ph-no-capture">
        <button type="button" className="button quiet market-back" onClick={event => closeDetail(event.detail)}>← 인플루언서 목록</button>
        {detailError ? <><p role="alert" className="notice">{detailError}</p><button className="button quiet" onClick={() => setDetailRetry(previous => previous + 1)}>상세 다시 불러오기</button></> : <p role="status">인플루언서 상세를 불러오고 있습니다…</p>}
      </article> : <article className="matching-card market-detail ph-no-capture">
        <button type="button" className="button quiet market-back" disabled={busy} onClick={event => closeDetail(event.detail)}>← 인플루언서 목록</button>
        <div className="card-heading"><div className="channel-identity">{detail.thumbnail ? <img className="channel-thumbnail" src={detail.thumbnail} alt="" width={52} height={52} /> : null}<div><p className="eyebrow">{creatorReputationLabel(detail.reputation)}</p><h3>{detail.title}</h3></div></div><Badge tone="info">{detailBadge}</Badge></div>
        <p>{detail.country ? countryLabel(detail.country) : "국가 미설정"} · 구독자 {detail.subscriber_count == null ? "비공개 또는 미제공" : `${number(detail.subscriber_count)}명`} · 공개 영상 {number(detail.video_count)}개 · 누적 조회수 {number(detail.view_count)}회{detail.avg_views != null ? ` · 최근 영상 평균 조회수 ${number(detail.avg_views)}회` : ""}</p>
        <dl className="detail-list">{detail.prices.map(price => <div key={price.ppl_type}><dt>{price.ppl_type_label}</dt><dd className="preserve-text">확정가 {feeWonLabel(price.price)}{price.cpv != null ? ` · 예상 CPV ${cpvLabel(price.cpv)}` : ""}</dd></div>)}</dl>
        <p className="small-muted">예상 CPV는 확정가 ÷ 최근 영상 평균 조회수이며{detail.avg_views != null ? ` (평균 ${number(detail.avg_views)}회)` : ""} 향후 광고 성과를 보장하지 않습니다.</p>
        {detail.youtube_id ? <a href={`https://www.youtube.com/channel/${encodeURIComponent(detail.youtube_id)}`} target="_blank" rel="noreferrer">YouTube 채널 보기 ↗</a> : null}
        {proposed ? <div role="status" className="setup-notice notice-action"><span>제안 상태: {proposal!.status_label} · 채팅에서 인플루언서와 이어서 협의하세요.</span><button className="button primary" type="button" onClick={() => onOpenThread(`offer:${proposal!.offer_id}`)}>채팅에서 이어하기</button></div> : !proposable.length ? <p className="setup-notice">제안하려면 먼저 내 의뢰에서 캠페인을 만들어 주세요.</p> : <form className="matching-form" onSubmit={submit}>
          <h4>{detail.my_proposal ? "다시 제안하기" : "이 인플루언서에게 제안하기"}</h4>
          <Select id="discovery-propose-campaign" label="제안 캠페인" value={campaignId} disabled={busy} onChange={setCampaignId} options={proposable.map(campaign => ({ value: campaign.id, label: campaign.title || campaign.brand }))} placeholder="캠페인 선택" />
          <Select id="discovery-propose-type" label="관심 PPL 유형" value={proposeType} disabled={busy} onChange={setProposeType} options={detail.prices.map(price => ({ value: price.ppl_type, label: `${price.ppl_type_label} · ${feeWonLabel(price.price)}` }))} />
          <FeeRangePicker key={`${selected}:${campaignId}`} label="제안 보수 범위" value={range} onChange={setRange} disabled={busy} />
          <label>제안 메시지<textarea required maxLength={5000} value={note} onChange={e => setNote(e.target.value)} placeholder="캠페인 소개·협업 조건·일정 안내" /></label>
          <p className="action-consent">제안하면 {detail.title}에게 캠페인 조건과 제안 메시지가 전달됩니다.</p>
          <div className="form-actions"><button className="button primary" type="submit" disabled={busy}>{busy ? "제안 중…" : "제안하기"}</button></div>
        </form>}
      </article>}
    </> : creators.length ? <div className={`market-list${loading ? " is-updating" : ""}`} role="group" aria-label="협업 가능 인플루언서 목록" aria-busy={loading || undefined}>
      {loading ? <p role="status" className="small-muted">목록을 갱신하고 있습니다…</p> : null}
      <p className="small-muted" ref={countRef} tabIndex={-1}>유형별 협업 조건 {number(total)}건</p>
      {creators.map(row => <button key={rowKey(row)} type="button" disabled={busy} data-market-key={rowKey(row)} className="market-item market-item--with-thumb" onClick={event => pick(row, event.detail)}>
        {row.thumbnail ? <img className="channel-thumbnail market-row-thumb" src={row.thumbnail} alt="" width={40} height={40} loading="lazy" decoding="async" /> : <span className="market-row-thumb" aria-hidden="true" />}
        <span className="market-row-main">
          <strong><Badge tone="info">{row.ppl_type_label}</Badge> {row.title}</strong>
          <small>{row.subscriber_count == null ? "구독자 비공개" : `구독자 ${number(row.subscriber_count)}명`} · {creatorReputationLabel(row.reputation)}</small>
        </span>
        <span className="market-row-meta">
          <span>확정가 {feeWonLabel(row.price)}</span>
          <span>{row.cpv != null ? `예상 CPV ${cpvLabel(row.cpv)}` : "예상 CPV 미집계"}</span>
          {row.my_proposal ? <em>제안 상태: {row.my_proposal.status_label}</em> : null}
        </span>
      </button>)}
      <nav className="market-pagination" aria-label="인플루언서 페이지">
        <button className="button quiet" disabled={busy || offset === 0} onClick={() => goPage(offset - PAGE_SIZE)}>이전</button>
        <span>{Math.floor(offset / PAGE_SIZE) + 1} / {Math.max(1, Math.ceil(total / PAGE_SIZE))}</span>
        <button className="button quiet" disabled={busy || offset + PAGE_SIZE >= total} onClick={() => goPage(offset + PAGE_SIZE)}>다음</button>
      </nav>
    </div> : error ? <div className="failure-state" role="alert"><h2>목록을 불러오지 못했습니다</h2><p>잠시 후 다시 시도해 주세요.</p><div className="empty-actions"><button className="button primary" onClick={() => setRetry(previous => previous + 1)}>다시 불러오기</button></div></div> : <EmptyState title="조건에 맞는 인플루언서가 없습니다" description={offset > 0 ? undefined : "새 인플루언서가 협업에 참여하면 이곳에 표시됩니다."} actions={offset > 0 ? <button className="button quiet" onClick={() => goPage(0)}>첫 페이지로</button> : undefined} />}
  </section>;
}
