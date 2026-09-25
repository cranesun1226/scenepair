"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { number, timestamp } from "@/lib/creator-api";
import { ageGroupLabel, countryLabel, genderLabel } from "@/lib/creator-labels";
import { directoryActionStarted, directoryExternalOpened } from "@/lib/directory-analytics";
import { youtubeChannelUrl } from "@/lib/external-links";
import { DISCOVERY_PARAM_KEYS, currentMarketParams, readMarketParams, serializeMarketParams, writeMarketParams, type MarketUrlState } from "@/lib/market-params";
import { matchingApi, type Campaign, type CreatorChannel, type Offer } from "@/lib/matching-api";
import { AUDIENCE_AGE_OPTIONS, PPL_TYPES, cpvLabel, feeWonLabel, parseAudience } from "@/lib/matching-options";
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
  { value: "target_share_desc", label: "타깃 비중 높은 순" },
  { value: "target_cpv_asc", label: "타깃 CPV 낮은 순" },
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
  const [targetAges, setTargetAges] = useState<string[]>(() => typeof window === "undefined" ? [] : [...new Set(new URLSearchParams(window.location.search).getAll("age"))].filter(age => AUDIENCE_AGE_OPTIONS.some(item => item.value === age)));
  const [targetGender, setTargetGender] = useState(() => typeof window === "undefined" ? "all" : (["female", "male"].includes(new URLSearchParams(window.location.search).get("gender") || "") ? new URLSearchParams(window.location.search).get("gender")! : "all"));
  const [analyticsEnabled, setAnalyticsEnabled] = useState<boolean | null>(null);
  const [detailId, setDetailId] = useState("");
  const [detail, setDetail] = useState<CreatorChannel | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState("");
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
  const targetSelectionReady = analyticsEnabled === true && targetAges.length > 0;
  const availableOrderings = targetSelectionReady ? ORDERINGS : ORDERINGS.filter(item => !item.value.startsWith("target_"));

  useEffect(() => {
    if (analyticsEnabled !== null && !targetSelectionReady && ordering.startsWith("target_")) setOrdering("updated");
  }, [analyticsEnabled, targetSelectionReady, ordering]);

  const reload = useCallback(async (signal?: AbortSignal) => {
    const params = new URLSearchParams({ limit: String(PAGE_SIZE), offset: String(offset), ordering: ordering.startsWith("target_") && !targetSelectionReady ? "updated" : ordering });
    if (appliedKeyword.trim()) params.set("keyword", appliedKeyword.trim());
    if (feeFilter.min) params.set("fee_min", feeFilter.min);
    if (feeFilter.max) params.set("fee_max", feeFilter.max);
    for (const code of pplFilter) params.append("ppl_type", code);
    if (campaignId) params.set("campaign_id", campaignId);
    if (hideContacted) params.set("hide_contacted", "1");
    for (const age of targetAges) params.append("age", age);
    if (targetGender !== "all") params.set("gender", targetGender);
    const result = await matchingApi<{ creators: CreatorChannel[]; total: number; analytics_enabled: boolean }>(`business/creator-channels/?${params}`, undefined, undefined, signal);
    if (signal?.aborted) return;
    setRows(result.creators); setTotal(result.total); setAnalyticsEnabled(result.analytics_enabled);
  }, [appliedKeyword, feeFilter, pplFilter, ordering, hideContacted, campaignId, offset, targetAges, targetGender, targetSelectionReady]);

  useEffect(() => {
    if (!detailId) return;
    const controller = new AbortController();
    const params = new URLSearchParams();
    for (const age of targetAges) params.append("age", age);
    if (targetGender !== "all") params.set("gender", targetGender);
    setDetailLoading(true); setDetailError("");
    void matchingApi<{ creator: CreatorChannel }>(`business/creators/${encodeURIComponent(detailId)}/?${params}`, undefined, undefined, controller.signal)
      .then(result => { if (!controller.signal.aborted) setDetail(result.creator); })
      .catch(error => { if (!controller.signal.aborted) setDetailError((error as Error).message); })
      .finally(() => { if (!controller.signal.aborted) setDetailLoading(false); });
    return () => controller.abort();
  }, [detailId, targetAges, targetGender]);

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
    const url = new URL(window.location.href);
    url.searchParams.delete("age"); url.searchParams.delete("gender");
    for (const age of targetAges) url.searchParams.append("age", age);
    if (targetGender !== "all") url.searchParams.set("gender", targetGender);
    if (url.href !== window.location.href) window.history.replaceState(null, "", url);
  }, [targetAges, targetGender]);

  useEffect(() => {
    const sync = () => {
      const state = readMarketParams(new URLSearchParams(window.location.search), ORDERINGS.map(item => item.value), "updated", PPL_TYPES.map(item => item.value));
      setKeyword(state.keyword); setAppliedKeyword(state.keyword);
      setPplFilter(previous => JSON.stringify(previous) === JSON.stringify(state.ppl) ? previous : state.ppl);
      setFeeFilter(previous => previous.min === state.min && previous.max === state.max ? previous : { min: state.min, max: state.max });
      setOrdering(state.ordering); setHideContacted(state.hideContacted); setCampaignId(state.campaign); setOffset((state.page - 1) * PAGE_SIZE);
      const params = new URLSearchParams(window.location.search);
      setTargetAges([...new Set(params.getAll("age"))].filter(age => AUDIENCE_AGE_OPTIONS.some(item => item.value === age)));
      setTargetGender(["female", "male"].includes(params.get("gender") || "") ? params.get("gender")! : "all");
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
  const campaignAudience = parseAudience(campaigns.find(item => item.id === campaignId)?.audience || "");
  const extraFilterCount = Number(!!feeFilter.min || !!feeFilter.max) + Number(hideContacted) + Number(targetAges.length > 0) + Number(targetGender !== "all");
  return <section ref={sectionRef} className="creator-market directory" aria-label="탐색">
    <SectionHeader title="인플루언서 탐색" />
    <div className="directory-target-controls">
      <Chips label="PPL 유형" options={PPL_TYPES} values={pplFilter} onChange={value => { setPplFilter(value); resetPage(); }} />
    </div>
    <form className="market-filters" role="search" aria-label="검색 조건" onSubmit={event => { event.preventDefault(); setAppliedKeyword(keyword); resetPage(); }}>
      <div className="market-keyword-search"><label className="filter-keyword"><span className="sr-only">검색</span><input value={keyword} maxLength={120} onChange={event => setKeyword(event.target.value)} placeholder="채널명" /></label><button className="button quiet" type="submit">검색</button></div>
      <details className="market-filter-options"><summary className="button quiet">추가 필터{extraFilterCount ? ` · ${extraFilterCount}개 적용` : ""}</summary>
        <div className="market-filter-body">
          {analyticsEnabled ? <div className="directory-audience-filters">
            <div className="chip-field"><span className="chip-label">목표 연령 · 18세 이상</span><div className="chip-group">{AUDIENCE_AGE_OPTIONS.map(age => <button key={age.value} type="button" className={targetAges.includes(age.value) ? "chip active" : "chip"} aria-pressed={targetAges.includes(age.value)} onClick={() => { setTargetAges(previous => previous.includes(age.value) ? previous.filter(item => item !== age.value) : [...previous, age.value]); resetPage(); }}>{age.label}</button>)}</div></div>
            <Select id="discovery-target-gender" label="목표 성별" value={targetGender} onChange={value => { setTargetGender(value); resetPage(); }} options={[{ value: "all", label: "전체" }, { value: "female", label: "여성" }, { value: "male", label: "남성" }]} />
            {campaignId && (campaignAudience.legacy ? <p className="directory-target-note">이 캠페인의 기존 연령 구간은 분석 구간과 다릅니다. 위에서 목표 연령을 다시 선택해 주세요.</p> : campaignAudience.ages.length ? <button type="button" className="button quiet" onClick={() => { setTargetAges(AUDIENCE_AGE_OPTIONS.filter(age => campaignAudience.ages.includes(age.label)).map(age => age.value)); setTargetGender(campaignAudience.gender === "여성" ? "female" : campaignAudience.gender === "남성" ? "male" : "all"); resetPage(); }}>캠페인 타깃 적용</button> : null)}
            <p className="directory-target-note">연령을 선택하면 로그인 시청자 비중과 타깃 CPV 추정치를 비교할 수 있습니다.</p>
          </div> : null}
          <FeeRangePicker label="희망 보수" value={feeFilter} resetLabel="전체" onChange={value => { setFeeFilter(value); resetPage(); }} />
          <label className="consent"><input type="checkbox" className="check" checked={hideContacted} onChange={event => { setHideContacted(event.target.checked); resetPage(); }} /><span>제안 진행 중 제외</span></label>
        </div></details>
      <Select id="discovery-ordering" label="정렬" hideLabel value={ordering.startsWith("target_") && !targetSelectionReady ? "updated" : ordering} onChange={value => { setOrdering(value); resetPage(); }} options={availableOrderings} />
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
        const primary = row.prices.find(item => item.ppl_type === row.primary_ppl_type) || row.prices[0];
        return <article key={row.channel_id} className={`directory-card${highlightId === row.channel_id ? " directory-card--highlight" : ""}`} data-market-key={row.channel_id}>
          <div className="directory-card-head"><div className="directory-identity">{row.thumbnail ? <img className="channel-thumbnail market-row-thumb" src={row.thumbnail} alt="" width={48} height={48} loading="lazy" decoding="async" /> : null}<div><h3>{url ? <a href={url} target="_blank" rel="noopener noreferrer" onClick={() => directoryExternalOpened("creator")}>{row.title} <span aria-hidden="true">↗</span></a> : row.title}</h3><p className="small-muted">{row.country ? countryLabel(row.country) : "국가 미설정"} · 구독자 {row.subscriber_count == null ? "비공개" : `${number(row.subscriber_count)}명`} · 영상 {number(row.video_count)}개</p></div></div><span className="directory-card-context">{creatorReputationLabel(row.reputation)}</span></div>
          <div className="directory-decision"><div><span>비교 유형</span><strong>{primary?.ppl_type_label || "유형 확인 중"}</strong><b>{feeWonLabel(primary?.price) || "가격 확인 중"}</b></div><div><span>{analyticsEnabled && targetAges.length ? "타깃 로그인 시청자 비중" : "최근 영상 평균 조회수"}</span><strong>{analyticsEnabled && targetAges.length ? row.target_share == null ? "데이터 없음" : `${number(row.target_share, 1)}%` : row.avg_views == null ? "집계 전" : `${number(row.avg_views)}회`}</strong></div><div><span>{analyticsEnabled && targetAges.length ? "타깃 CPV 추정" : "참고 CPV"}</span><strong>{analyticsEnabled && targetAges.length ? row.target_cpv == null ? "산정 불가" : cpvLabel(row.target_cpv) : primary?.cpv == null ? "산정 전" : cpvLabel(primary.cpv)}</strong></div></div>
          <p className="directory-method">{analyticsEnabled && targetAges.length ? "확정가 ÷ (최근 공개 영상 평균 조회수 × 90일 로그인 시청자 비중). 실제 광고 도달 비용은 아닙니다." : "참고 CPV는 확정가 ÷ 최근 공개 영상 평균 조회수입니다."}</p>
          <div className="directory-card-actions"><button className="button quiet" type="button" onClick={() => { setDetailId(row.channel_id); setDetail(null); }}>채널 상세</button>{isOpenOfferRef(proposal) ? <><span className="small-muted">제안 상태: {proposal!.status_label}</span><button className="button quiet" type="button" onClick={() => onOpenThread(`offer:${proposal!.offer_id}`)}>채팅에서 이어하기</button></> : proposable.length ? <button className="button primary" type="button" onClick={() => openProposal(row)}>제안하기</button> : <span className="small-muted">제안하려면 먼저 내 의뢰에서 캠페인을 만들어 주세요.</span>}</div>
        </article>;
      })}
      <nav className="market-pagination" aria-label="탐색 페이지"><button className="button quiet" disabled={offset === 0 || busy} onClick={() => goPage(offset - PAGE_SIZE)}>이전</button><span>{Math.floor(offset / PAGE_SIZE) + 1} / {Math.max(1, Math.ceil(total / PAGE_SIZE))}</span><button className="button quiet" disabled={offset + PAGE_SIZE >= total || busy} onClick={() => goPage(offset + PAGE_SIZE)}>다음</button></nav>
    </div> : error ? <div className="failure-state" role="alert"><h2>목록을 불러오지 못했습니다</h2><button className="button primary" onClick={() => setRetry(value => value + 1)}>다시 불러오기</button></div> : <EmptyState title="조건에 맞는 인플루언서가 없습니다" actions={offset > 0 ? <button className="button quiet" onClick={() => goPage(0)}>첫 페이지로</button> : undefined} />}
    {detailId ? <Modal variant="sheet" title={detail?.title || "채널 상세"} onClose={() => { setDetailId(""); setDetail(null); }}>
      {detailLoading ? <p role="status">채널 정보를 불러오고 있습니다…</p> : detailError ? <div role="alert" className="notice">{detailError}<button className="button quiet" type="button" onClick={() => { setDetailId(""); setDetail(null); }}>닫기</button></div> : detail ? <ChannelDetail channel={detail} targetAges={targetAges} onPropose={proposable.length ? () => { setDetailId(""); openProposal(detail); } : undefined} /> : null}
    </Modal> : null}
    {selected ? <Modal title={`${selected.title}에게 제안하기`} onClose={() => { if (!busy) { setSelected(null); setError(""); } }}>
      {error ? <p role="alert" className="notice">{error}</p> : null}
      <form className="matching-form" onSubmit={submit}><Select id="discovery-propose-campaign" label="제안 캠페인" value={campaignId} disabled={busy} onChange={setCampaignId} options={proposable.map(item => ({ value: item.id, label: item.title || item.brand }))} /><Select id="discovery-propose-type" label="관심 PPL 유형" value={proposeType} disabled={busy} onChange={setProposeType} options={selected.prices.map(item => ({ value: item.ppl_type, label: `${item.ppl_type_label} · ${feeWonLabel(item.price)}` }))} /><FeeRangePicker label="제안 보수 범위" value={range} onChange={setRange} disabled={busy} /><label>제안 메시지<textarea required maxLength={5000} value={note} onChange={event => setNote(event.target.value)} placeholder="캠페인 소개·협업 조건·일정 안내" /></label><p className="action-consent">제안하면 {selected.title}에게 캠페인 조건과 제안 메시지가 전달됩니다.</p><div className="form-actions"><button className="button primary" type="submit" disabled={busy}>{busy ? "제안 중…" : "제안하기"}</button></div></form>
    </Modal> : null}
  </section>;
}

function ChannelDetail({ channel, targetAges, onPropose }: { channel: CreatorChannel; targetAges: string[]; onPropose?: () => void }) {
  const reports = channel.reports || {};
  const demographic = reports.demographics_90;
  const countries = reports.countries_90;
  const matrix = [...(demographic?.rows || [])].sort((a, b) => String(a.ageGroup).localeCompare(String(b.ageGroup)) || String(a.gender).localeCompare(String(b.gender)));
  return <div className="channel-detail">
    <div className="channel-detail-intro"><p>구독자 {channel.subscriber_count == null ? "비공개" : `${number(channel.subscriber_count)}명`} · 공개 영상 {number(channel.video_count)}개</p><p>최근 공개 영상 평균 조회수 <strong>{channel.avg_views == null ? "집계 전" : `${number(channel.avg_views)}회`}</strong>{channel.avg_views_at ? ` · 갱신 ${timestamp(channel.avg_views_at)}` : ""}</p></div>
    {targetAges.length ? <section className="channel-detail-section"><h3>선택한 타깃 비교</h3><div className="channel-detail-metrics"><div><span>로그인 시청자 비중</span><strong>{channel.target_share == null ? "데이터 없음" : `${number(channel.target_share, 1)}%`}</strong></div>{channel.prices.map(price => <div key={price.ppl_type}><span>{price.ppl_type_label} · {feeWonLabel(price.price)}</span><strong>{price.target_cpv == null ? "산정 불가" : `${cpvLabel(price.target_cpv)} 추정`}</strong></div>)}</div><p>타깃 CPV는 확정가 ÷ (최근 공개 영상 평균 조회수 × 90일 로그인 시청자 비중)입니다. 쇼츠와 롱폼을 구분하지 않는 비교용 추정치이며 실제 광고 도달 비용은 아닙니다.</p></section> : null}
    <section className="channel-detail-section"><h3>최근 성과</h3><div className="channel-detail-metrics">{([28, 90] as const).map(period => { const report = reports[`summary_${period}`]; const row = report?.rows[0]; return <div key={period}><span>최근 {period}일 · {report ? timestamp(report.collected_at) : "자료 없음"}</span><strong>{row?.views == null ? "조회수 없음" : `${number(row.views)}회 조회`}</strong>{row?.averageViewPercentage != null ? <span>평균 시청 비율 {number(row.averageViewPercentage, 1)}%</span> : null}</div>; })}</div></section>
    <section className="channel-detail-section"><h3>연령×성별 · 90일</h3><p>YouTube 로그인 시청자 비율입니다. 전체 시청자의 구성이나 광고 도달을 뜻하지 않습니다. {demographic ? `수집 ${timestamp(demographic.collected_at)}` : "현재 제공된 자료가 없습니다."}</p>{matrix.length ? <div className="channel-detail-matrix" role="table" aria-label="연령과 성별 시청자 비율">{matrix.map((row, index) => <div className="channel-detail-matrix-row" role="row" key={`${row.ageGroup}-${row.gender}-${index}`}><span role="cell">{ageGroupLabel(String(row.ageGroup))}</span><span role="cell">{genderLabel(String(row.gender))}</span><strong role="cell">{number(row.viewerPercentage, 1)}%</strong></div>)}</div> : null}</section>
    <section className="channel-detail-section"><h3>국가별 조회 · 90일</h3><p>시청자 수가 아닌 조회 횟수입니다. {countries ? `수집 ${timestamp(countries.collected_at)}` : "현재 제공된 자료가 없습니다."}</p>{countries?.rows.length ? <div className="channel-detail-matrix">{countries.rows.slice(0, 8).map((row, index) => <div className="channel-detail-matrix-row" key={`${row.country}-${index}`}><span>{countryLabel(String(row.country))}</span><strong>{number(row.views)}회</strong></div>)}</div> : null}</section>
    <section className="channel-detail-section"><h3>최근 공개 영상</h3>{channel.videos?.length ? <ul className="channel-detail-videos">{channel.videos.map(video => <li key={video.youtube_id}><a href={`https://www.youtube.com/watch?v=${encodeURIComponent(video.youtube_id)}`} target="_blank" rel="noopener noreferrer">{video.title} ↗</a><span>{video.view_count == null ? "조회수 없음" : `${number(video.view_count)}회`}</span></li>)}</ul> : <p>공개 영상 정보를 확인할 수 없습니다.</p>}</section>
    {onPropose ? <div className="channel-detail-actions"><button className="button primary" type="button" onClick={onPropose}>이 채널에 제안하기</button></div> : null}
  </div>;
}
