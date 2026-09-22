"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { channelTitle, number, timestamp, type Channel } from "@/lib/creator-api";
import { matchingApi, type Collaboration, type DirectoryCompany, type DiscoverItem, type MarketCampaign, type Offer } from "@/lib/matching-api";
import { collaborationGate, type CollaborationCheck } from "@/lib/collaboration-eligibility";
import { isKeyboardActivation } from "@/lib/focus-origin";
import { createSkipFirstRun } from "@/lib/skip-first-run";
import { DISCOVER_PARAM_KEYS, currentMarketParams, readMarketParams, serializeMarketParams, writeMarketParams, type MarketUrlState } from "@/lib/market-params";
import { PPL_TYPES, feeRangeLabel } from "@/lib/matching-options";
import { SHARED_DATA_OPTIONS, companyReputationLabel, validateApplicationInput, validatePitchInput } from "@/lib/safety";
import { isOpenOfferRef } from "@/lib/thread-format";
import { ExactFeeInput } from "./fee-exact";
import { FeeRangePicker, type FeeRange } from "./fee-range";
import { useDetailUrl } from "./use-url-tab";
import { Badge, Chips, EmptyState, SectionHeader, Select } from "./ui";

const PAGE_SIZE = 20;

const ORDERINGS = [
  { value: "recent", label: "최신순" },
  { value: "budget_desc", label: "예산 높은 순" },
];

function itemKey(item: DiscoverItem) {
  return item.kind === "campaign" ? `campaign:${item.campaign.id}` : `company:${item.company.id}`;
}

function companyBudget(company: DirectoryCompany) {
  return feeRangeLabel(company.budget_min, company.budget_max) || "협의";
}

/** 현재 페이지에 없는 드릴다운 대상을 별도 조회 캐시에서 복원한다. */
function extraItem(selected: string, campaigns: Record<string, MarketCampaign>, companies: Record<number, DirectoryCompany>): DiscoverItem | null {
  if (selected.startsWith("campaign:")) {
    const campaign = campaigns[selected.slice("campaign:".length)];
    return campaign ? { kind: "campaign", campaign } : null;
  }
  if (selected.startsWith("company:")) {
    const company = companies[Number(selected.slice("company:".length))];
    return company ? { kind: "company", company } : null;
  }
  return null;
}

function ParticipationGuidance({ gate, channelId, onConnectChannel, onConfigureChannel, onRetry }: {
  gate: ReturnType<typeof collaborationGate>;
  channelId?: string;
  onConnectChannel: () => void;
  onConfigureChannel: (channelId: string) => void;
  onRetry: () => void;
}) {
  if (gate === "connect") return <p className="setup-notice">지원하려면 먼저 YouTube 채널을 연결해 주세요. <button type="button" className="inline-action" onClick={onConnectChannel}>채널 연결로 이동</button></p>;
  if (gate === "checking") return <p role="status" className="setup-notice">채널의 매칭 참여 상태를 확인하고 있습니다…</p>;
  if (gate === "error") return <p role="alert" className="setup-notice">매칭 참여 상태를 확인하지 못했습니다. 다시 확인하거나 채널 조건을 열어 주세요. <button type="button" className="inline-action" onClick={onRetry}>다시 확인</button>{channelId ? <> · <button type="button" className="inline-action" onClick={() => onConfigureChannel(channelId)}>채널 조건 설정</button></> : null}</p>;
  if (gate === "setup" && channelId) return <p className="setup-notice">연결된 채널의 매칭 참여 조건을 저장해야 지원·역제안을 보낼 수 있습니다. <button type="button" className="inline-action" onClick={() => onConfigureChannel(channelId)}>채널 조건 설정</button></p>;
  return null;
}

export function DiscoverFeed({ channels, csrf, onChanged, onOpenThread, onConnectChannel, onConfigureChannel }: { channels: Channel[]; csrf: string; onChanged: () => Promise<void>; onOpenThread: (id: string) => void; onConnectChannel: () => void; onConfigureChannel: (channelId: string) => void }) {
  const sectionRef = useRef<HTMLElement>(null);
  const countRef = useRef<HTMLParagraphElement>(null);
  const pageTurnRef = useRef(false);
  const toggleFocusTarget = useRef<string | null>(null);
  const [shouldToggleScroll] = useState(createSkipFirstRun);
  const pitchAttempt = useRef<{ payload: string; key: string } | null>(null);
  const [initialParams] = useState(() => typeof window === "undefined" ? null : readMarketParams(new URLSearchParams(window.location.search), ORDERINGS.map(option => option.value), "recent", PPL_TYPES.map(item => item.value)));
  const [keyword, setKeyword] = useState(initialParams?.keyword || "");
  const [appliedKeyword, setAppliedKeyword] = useState(initialParams?.keyword || "");
  const [budgetRange, setBudgetRange] = useState<FeeRange>({ min: initialParams?.min || "", max: initialParams?.max || "" });
  const [pplFilter, setPplFilter] = useState<string[]>(initialParams?.ppl || []);
  const [ordering, setOrdering] = useState(initialParams?.ordering || "recent");
  const [hideContacted, setHideContacted] = useState(initialParams?.hideContacted || false);
  const [offset, setOffset] = useState(((initialParams?.page || 1) - 1) * PAGE_SIZE);
  const { selected, setSelected, detailOpen, setDetailOpen, closeDetailView } = useDetailUrl("opportunity");
  const [retry, setRetry] = useState(0);
  const [items, setItems] = useState<DiscoverItem[]>([]);
  const [total, setTotal] = useState(0);
  const [extraCampaigns, setExtraCampaigns] = useState<Record<string, MarketCampaign>>({});
  const [extraCompanies, setExtraCompanies] = useState<Record<number, DirectoryCompany>>({});
  const [drilling, setDrilling] = useState(false);
  const [panelLoading, setPanelLoading] = useState(false);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const [successOffer, setSuccessOffer] = useState("");
  const [channelId, setChannelId] = useState("");
  const [profileChecks, setProfileChecks] = useState<Record<string, CollaborationCheck>>({});
  const [profileRetry, setProfileRetry] = useState(0);
  const [fee, setFee] = useState("");
  const [pplType, setPplType] = useState("");
  const [idea, setIdea] = useState("");
  const [schedule, setSchedule] = useState("");
  const [shared, setShared] = useState<string[]>([]);

  const reload = useCallback(async (signal?: AbortSignal) => {
    const params = new URLSearchParams({ limit: String(PAGE_SIZE), offset: String(offset), ordering });
    if (appliedKeyword.trim()) params.set("keyword", appliedKeyword.trim());
    if (budgetRange.min !== "") params.set("budget_min", budgetRange.min);
    if (budgetRange.max !== "") params.set("budget_max", budgetRange.max);
    for (const code of pplFilter) params.append("ppl_type", code);
    if (hideContacted) params.set("hide_contacted", "1");
    const data = await matchingApi<{ items: DiscoverItem[]; total: number }>(`matching/discover/?${params}`, undefined, undefined, signal);
    if (signal?.aborted) return;
    setItems(data.items);
    setTotal(data.total);
  }, [appliedKeyword, budgetRange, pplFilter, ordering, hideContacted, offset]);

  useEffect(() => {
    const controller = new AbortController();
    // 갱신 중에는 기존 목록을 유지한다. 첫 로딩 때만 목록이 빈다.
    setLoading(true); setError(""); setSuccess("");
    void reload(controller.signal)
      .catch(e => { if (!controller.signal.aborted) setError((e as Error).message); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [reload, retry]);

  useEffect(() => {
    setFee(""); setPplType("");
    setIdea(""); setSchedule(""); setShared([]);
  }, [selected]);

  useEffect(() => {
    const target = toggleFocusTarget.current;
    toggleFocusTarget.current = null;
    // 마운트 때는 최상단 스크롤을 유지하고 목록·상세 전환 때만 스크롤한다.
    if (!shouldToggleScroll()) return;
    sectionRef.current?.scrollIntoView({ block: "start" });
    // 사라지는 버튼에 갇힌 키보드 포커스만 보이는 대상으로 옮긴다.
    if (target) sectionRef.current?.querySelector<HTMLElement>(target)?.focus({ preventScroll: true });
  }, [detailOpen, selected, shouldToggleScroll]);

  const connectedChannels = channels.filter(channel => channel.status === "CONNECTED");
  const connectedChannelIds = connectedChannels.map(channel => channel.id);
  const connectedChannelKey = JSON.stringify(connectedChannelIds);

  useEffect(() => {
    const ids = JSON.parse(connectedChannelKey) as string[];
    setProfileChecks(Object.fromEntries(ids.map(id => [id, { status: "checking" as const }])));
    if (!ids.length) return;
    const controller = new AbortController();
    void Promise.all(ids.map(async id => {
      try {
        const result = await matchingApi<{ profile: Collaboration }>(`matching/channels/${id}/profile/`, undefined, undefined, controller.signal);
        return [id, { status: "ready", eligible: result.profile.eligible }] as const;
      } catch {
        return [id, { status: "error" }] as const;
      }
    })).then(entries => {
      if (!controller.signal.aborted) setProfileChecks(Object.fromEntries(entries));
    });
    return () => controller.abort();
  }, [connectedChannelKey, profileRetry]);

  const checks = connectedChannels.map(channel => profileChecks[channel.id] || { status: "checking" as const });
  const gate = collaborationGate(connectedChannels.length, checks);
  const eligibleChannels = connectedChannels.filter(channel => profileChecks[channel.id]?.status === "ready" && profileChecks[channel.id]?.eligible === true);
  const eligibleChannelIds = eligibleChannels.map(channel => channel.id);
  const eligibleChannelKey = JSON.stringify(eligibleChannelIds);
  const activeChannelId = eligibleChannelIds.includes(channelId) ? channelId : eligibleChannelIds[0] || "";
  const failedProfileCount = checks.filter(check => check.status === "error").length;

  useEffect(() => {
    if (eligibleChannelIds.includes(channelId)) return;
    setChannelId(eligibleChannelIds[0] || connectedChannelIds[0] || "");
  }, [eligibleChannelKey, connectedChannelKey, channelId]);

  function resetPage() {
    toggleFocusTarget.current = null; setOffset(0); setDetailOpen(false);
    setExtraCampaigns({}); setExtraCompanies({});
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
    const state: MarketUrlState = { keyword: appliedKeyword, ppl: pplFilter, min: budgetRange.min, max: budgetRange.max, ordering, hideContacted, page: Math.floor(offset / PAGE_SIZE) + 1, campaign: "" };
    const filters = serializeMarketParams(state, "recent", false, DISCOVER_PARAM_KEYS);
    const prev = filterSyncRef.current;
    filterSyncRef.current = { filters, offset };
    const url = new URL(window.location.href);
    if (currentMarketParams(url.searchParams, DISCOVER_PARAM_KEYS) === serializeMarketParams(state, "recent", true, DISCOVER_PARAM_KEYS)) return;
    writeMarketParams(url, state, "recent", DISCOVER_PARAM_KEYS);
    if (prev !== null && prev.filters === filters && prev.offset !== offset) window.history.pushState(null, "", url);
    else window.history.replaceState(null, "", url);
  }, [appliedKeyword, pplFilter, budgetRange, ordering, hideContacted, offset]);

  useEffect(() => {
    const sync = () => {
      const params = readMarketParams(new URLSearchParams(window.location.search), ORDERINGS.map(option => option.value), "recent", PPL_TYPES.map(item => item.value));
      setKeyword(params.keyword); setAppliedKeyword(params.keyword);
      // 같은 값의 새 배열·객체는 리렌더·재조회를 일으키므로 건너뛴다.
      setPplFilter(previous => JSON.stringify(previous) === JSON.stringify(params.ppl) ? previous : params.ppl);
      setBudgetRange(previous => previous.min === params.min && previous.max === params.max ? previous : { min: params.min, max: params.max });
      setOrdering(params.ordering);
      setHideContacted(params.hideContacted);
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

  function pick(item: DiscoverItem, detail: number) {
    toggleFocusTarget.current = isKeyboardActivation(detail) ? ".market-detail .market-back" : null;
    setSelected(itemKey(item)); setDetailOpen(true); setError(""); setSuccess(""); setSuccessOffer("");
  }

  function closeDetail(detail: number) {
    toggleFocusTarget.current = isKeyboardActivation(detail) ? `.market-item[data-market-key="${CSS.escape(selected)}"]` : null;
    closeDetailView();
  }

  /** 상세 안에서 광고주·캠페인으로 이동한다. 목록에 없으면 상세 API로 직접 조회한다. */
  async function openCampaign(campaignId: string, detail: number) {
    if (drilling) return;
    const found = items.find(item => item.kind === "campaign" && item.campaign.id === campaignId);
    if (found || extraCampaigns[campaignId]) {
      toggleFocusTarget.current = isKeyboardActivation(detail) ? ".market-detail .market-back" : null;
      setSelected(`campaign:${campaignId}`); setDetailOpen(true); setError(""); setSuccess(""); setSuccessOffer("");
      return;
    }
    toggleFocusTarget.current = isKeyboardActivation(detail) ? ".market-detail .market-back" : null;
    setDrilling(true); setError("");
    try {
      const data = await matchingApi<{ campaign: MarketCampaign }>(`matching/campaigns/${campaignId}/`);
      setExtraCampaigns(previous => ({ ...previous, [data.campaign.id]: data.campaign }));
      setSelected(`campaign:${data.campaign.id}`); setDetailOpen(true); setSuccess(""); setSuccessOffer("");
    } catch (e) { setError((e as Error).message); }
    finally { setDrilling(false); }
  }

  async function openCompany(companyId: number, detail: number) {
    if (drilling) return;
    const found = items.some(item => item.kind === "company" && item.company.id === companyId) || extraCompanies[companyId];
    if (found) {
      toggleFocusTarget.current = isKeyboardActivation(detail) ? ".market-detail .market-back" : null;
      setSelected(`company:${companyId}`); setDetailOpen(true); setError(""); setSuccess(""); setSuccessOffer("");
      return;
    }
    toggleFocusTarget.current = isKeyboardActivation(detail) ? ".market-detail .market-back" : null;
    setDrilling(true); setError("");
    try {
      const data = await matchingApi<{ company: DirectoryCompany }>(`matching/companies/${companyId}/`);
      setExtraCompanies(previous => ({ ...previous, [data.company.id]: data.company }));
      setSelected(`company:${data.company.id}`); setDetailOpen(true); setSuccess(""); setSuccessOffer("");
    } catch (e) { setError((e as Error).message); }
    finally { setDrilling(false); }
  }

  const current = items.find(item => itemKey(item) === selected) || extraItem(selected, extraCampaigns, extraCompanies);
  const campaign: MarketCampaign | null = current?.kind === "campaign" ? current.campaign : null;
  const company: DirectoryCompany | null = current?.kind === "company" ? current.company : null;
  const applied = isOpenOfferRef(campaign?.my_application || null);
  const pitched = isOpenOfferRef(company?.my_pitch || null);

  /** 공유 URL로 열린 상세가 현재 목록에 없으면 직접 조회한다. */
  useEffect(() => {
    if (!detailOpen || !selected || loading || drilling) return;
    if (items.some(item => itemKey(item) === selected)) return;
    if (extraItem(selected, extraCampaigns, extraCompanies)) return;
    let cancelled = false;
    setDrilling(true);
    const key = selected;
    const request = key.startsWith("campaign:")
      ? matchingApi<{ campaign: MarketCampaign }>(`matching/campaigns/${key.slice("campaign:".length)}/`).then(data => {
        if (!cancelled) setExtraCampaigns(previous => ({ ...previous, [data.campaign.id]: data.campaign }));
      })
      : key.startsWith("company:")
        ? matchingApi<{ company: DirectoryCompany }>(`matching/companies/${key.slice("company:".length)}/`).then(data => {
          if (!cancelled) setExtraCompanies(previous => ({ ...previous, [data.company.id]: data.company }));
        })
        : Promise.reject(new Error("주소를 확인해 주세요."));
    void request
      .catch(e => { if (!cancelled) { setError((e as Error).message); setDetailOpen(false); } })
      .finally(() => { if (!cancelled) setDrilling(false); });
    return () => { cancelled = true; };
  }, [detailOpen, selected, loading, drilling, items, extraCampaigns, extraCompanies]);

  /** 캠페인 상세의 광고주 패널에 쓰는 공개 캠페인 목록. 목록에 없으면 직접 조회한다. */
  const panelFromList = campaign ? items.find((item): item is Extract<DiscoverItem, { kind: "company" }> => item.kind === "company" && item.company.id === campaign.company_id) : undefined;
  const panelCompany = panelFromList?.company ?? (campaign ? extraCompanies[campaign.company_id] ?? null : null);
  const panelCampaignId = campaign?.id;
  const panelCompanyId = campaign?.company_id;
  useEffect(() => {
    if (!panelCampaignId || panelCompanyId == null || panelCompany || panelLoading) return;
    let cancelled = false;
    setPanelLoading(true);
    void matchingApi<{ company: DirectoryCompany }>(`matching/companies/${panelCompanyId}/`)
      .then(data => { if (!cancelled) setExtraCompanies(previous => ({ ...previous, [data.company.id]: data.company })); })
      .catch(() => { /* 기본 광고주 정보는 캠페인 응답으로 표시한다 */ })
      .finally(() => { if (!cancelled) setPanelLoading(false); });
    return () => { cancelled = true; };
  }, [panelCampaignId, panelCompanyId, panelCompany, panelLoading]);

  async function submitApply(event: React.FormEvent) {
    event.preventDefault();
    if (!campaign || busy) return;
    if (!eligibleChannelIds.includes(activeChannelId)) { setError("채널의 매칭 참여 조건을 확인해 주세요."); return; }
    const amount = fee === "" ? NaN : Number(fee);
    const effectivePplType = pplType || campaign?.desired_ppl_type || "";
    const invalid = validateApplicationInput({ fee: amount, pplType: effectivePplType, idea, schedule, sharedFields: shared });
    if (invalid || !activeChannelId) { setError(invalid || "지원할 채널을 선택해 주세요."); return; }
    setBusy(true); setError(""); setSuccess("");
    try {
      const result = await matchingApi<{ offer: Offer }>(`matching/campaigns/${campaign.id}/apply/`, csrf, {
        channel_id: activeChannelId,
        creator_fee: amount,
        ppl_type: effectivePplType,
        idea: idea.trim(),
        available_schedule: schedule.trim(),
        shared_fields: shared,
      });
      setFee(""); setPplType(""); setIdea(""); setSchedule(""); setShared([]);
      setSuccess("캠페인에 지원했습니다. 광고주가 검토하면 채팅에서 이어서 협의합니다.");
      setSuccessOffer(result.offer.id);
      setExtraCampaigns({}); setExtraCompanies({});
      await reload();
      await onChanged();
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  async function submitPitch(event: React.FormEvent) {
    event.preventDefault();
    if (!company || busy) return;
    if (!eligibleChannelIds.includes(activeChannelId)) { setError("채널의 매칭 참여 조건을 확인해 주세요."); return; }
    const amount = fee === "" ? NaN : Number(fee);
    const invalid = validatePitchInput({ channelId: activeChannelId, fee: amount, pplType, idea, schedule, sharedFields: shared });
    if (invalid) { setError(invalid); return; }
    setBusy(true); setError(""); setSuccess("");
    try {
      const payload = {
        channel_id: activeChannelId,
        creator_fee: amount,
        ppl_type: pplType,
        idea: idea.trim(),
        available_schedule: schedule.trim(),
        shared_fields: shared,
      };
      const fingerprint = JSON.stringify({ companyId: company.id, ...payload });
      if (pitchAttempt.current?.payload !== fingerprint) pitchAttempt.current = { payload: fingerprint, key: crypto.randomUUID() };
      const result = await matchingApi<{ offer: Offer }>(`matching/companies/${company.id}/pitch/`, csrf, { ...payload, client_key: pitchAttempt.current.key });
      pitchAttempt.current = null;
      setFee(""); setPplType(""); setIdea(""); setSchedule(""); setShared([]);
      setSuccess("광고주에 역제안을 보냈습니다. 수락 전에도 채팅에서 조건을 협의할 수 있습니다.");
      setSuccessOffer(result.offer.id);
      setExtraCampaigns({}); setExtraCompanies({});
      await reload();
      await onChanged();
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  const listRowBusy = busy || drilling;

  return <section ref={sectionRef} className={`creator-market${detailOpen ? " market-detail-open" : ""}`} aria-label="탐색">
    {error ? <div role="alert" className="notice">{error}</div> : null}
    {success ? <div role="status" className="success-notice notice-action"><span>{success}</span>{successOffer ? <button className="button primary" type="button" onClick={() => onOpenThread(`offer:${successOffer}`)}>채팅에서 이어하기</button> : null}</div> : null}
    {!detailOpen ? <SectionHeader title="캠페인·광고주 탐색" /> : null}
    <form className="market-filters" hidden={detailOpen} role="search" aria-label="검색 조건" onSubmit={event => { event.preventDefault(); setAppliedKeyword(keyword); resetPage(); }}>
      <div className="market-keyword-search"><label className="filter-keyword">검색<input value={keyword} disabled={busy} maxLength={120} onChange={e => setKeyword(e.target.value)} placeholder="제목·브랜드·광고주명" /></label><button className="button quiet" type="submit" disabled={busy}>검색</button></div>
      <details className="market-filter-options">
        <summary className="button quiet">필터{(pplFilter.length + Number(budgetRange.min !== "" || budgetRange.max !== "") + Number(hideContacted)) > 0 ? ` · ${pplFilter.length + Number(budgetRange.min !== "" || budgetRange.max !== "") + Number(hideContacted)}개 적용` : ""}</summary>
        <div className="market-filter-body">
      <div className="chip-field">
        <Chips label="희망 PPL 유형" options={PPL_TYPES} values={pplFilter} disabled={busy} onChange={value => { setPplFilter(value); resetPage(); }} />
        {pplFilter.length ? <button type="button" className="inline-action" disabled={busy} onClick={() => { setPplFilter([]); resetPage(); }}>전체</button> : null}
      </div>
      <FeeRangePicker label="예산 범위" value={budgetRange} disabled={busy} resetLabel="전체" onChange={value => { setBudgetRange(value); resetPage(); }} />
      <label className="consent"><input type="checkbox" className="check" checked={hideContacted} disabled={busy} onChange={e => { setHideContacted(e.target.checked); resetPage(); }} /><span>진행 중 제외</span></label>
        </div>
      </details>
      <Select id="discover-ordering" label="정렬" value={ordering} disabled={busy} onChange={value => { setOrdering(value); resetPage(); }} options={ORDERINGS} />

    </form>
    {!items.length && loading ? <p role="status">협업 기회를 불러오고 있습니다…</p> : detailOpen ? <>
      {!current ? <article className="matching-card market-detail ph-no-capture">
        <button type="button" className="button quiet market-back" onClick={event => closeDetail(event.detail)}>← 목록으로</button>
        <p role="status">상세를 불러오고 있습니다…</p>
      </article> : campaign ? <article className="matching-card market-detail ph-no-capture">
        <button type="button" className="button quiet market-back" disabled={listRowBusy} onClick={event => closeDetail(event.detail)}>← 목록으로</button>
        <div className="card-heading"><div><p className="eyebrow">{campaign.company_name} · {campaign.company_verification} · {companyReputationLabel(campaign.company_reputation)}</p><h3>{campaign.title || campaign.brand}</h3></div><Badge tone="info">캠페인</Badge></div>
        <dl className="detail-list">{[["캠페인 목표", campaign.objective], ["희망 PPL 유형", campaign.desired_ppl_type_label || "미정"], ["목표 시청자", campaign.audience], ["광고주 총예산", feeRangeLabel(campaign.budget_min, campaign.budget_max) || "협의"], ["희망 일정", campaign.schedule], ["산출물·필수 메시지", campaign.deliverables], ["활용 권리", campaign.rights], ["수정 횟수", `${campaign.revisions}회`]].map(([label, value]) => <div key={label}><dt>{label}</dt><dd className="preserve-text">{value}</dd></div>)}</dl>
        {campaign.product_url ? <a href={campaign.product_url} target="_blank" rel="noreferrer">제품 보기 ↗</a> : null}
        <p className="small-muted">공개 {campaign.published_at ? timestamp(campaign.published_at) : ""}</p>
        <details className="company-panel">
          <summary>광고주 정보 · 다른 캠페인</summary>
          <p><strong>{campaign.company_name}</strong> · {campaign.company_verification} · {companyReputationLabel(campaign.company_reputation)}</p>
          {campaign.company_website ? <a href={campaign.company_website} target="_blank" rel="noreferrer">광고주 사이트 보기 ↗</a> : null}
          {panelCompany ? panelCompany.open_campaigns.length ? <ul className="action-list">{panelCompany.open_campaigns.map(entry => <li key={entry.id}><div className="action-item"><span className="action-item-copy"><strong>{entry.title}</strong><small>예산 {feeRangeLabel(entry.budget_min, entry.budget_max)}</small></span>{entry.id === campaign.id ? <span className="small-muted">현재 캠페인</span> : <button type="button" className="button quiet" disabled={listRowBusy} onClick={event => void openCampaign(entry.id, event.detail)}>보기</button>}</div></li>)}</ul>
            : <p className="small-muted">현재 공개 캠페인이 없습니다.</p>
            : panelLoading ? <p role="status" className="small-muted">광고주의 다른 캠페인을 불러오고 있습니다…</p> : null}
          <div className="company-panel-actions"><button type="button" className="button quiet" disabled={listRowBusy} onClick={event => void openCompany(campaign.company_id, event.detail)}>광고주 상세 보기</button></div>
        </details>
        {applied ? <div role="status" className="setup-notice notice-action"><span>지원 상태: {campaign.my_application!.status_label} · 채팅에서 광고주와 이어서 협의하세요.</span><button className="button primary" type="button" onClick={() => onOpenThread(`offer:${campaign.my_application!.offer_id}`)}>채팅에서 이어하기</button></div> : gate !== "eligible" ? <ParticipationGuidance gate={gate} channelId={channelId || connectedChannels[0]?.id} onConnectChannel={onConnectChannel} onConfigureChannel={onConfigureChannel} onRetry={() => setProfileRetry(value => value + 1)} /> : <>
          {failedProfileCount ? <p role="status" className="setup-notice">일부 채널의 참여 상태를 확인하지 못했습니다. 확인에 성공한 채널만 선택할 수 있습니다. <button type="button" className="inline-action" onClick={() => setProfileRetry(value => value + 1)}>다시 확인</button></p> : null}
          <form className="matching-form" onSubmit={submitApply}>
            <h4>{campaign.my_application ? "다시 지원하기" : "이 캠페인에 지원하기"}</h4>
            <Select id="discover-apply-channel" label="지원 채널" value={activeChannelId} disabled={busy} onChange={setChannelId} options={eligibleChannels.map(channel => ({ value: channel.id, label: channelTitle(channel) }))} />
            <Select id="discover-apply-ppl-type" label="PPL 유형" value={pplType || campaign?.desired_ppl_type || ""} disabled={busy} onChange={setPplType} options={PPL_TYPES} />
            <ExactFeeInput label="희망 보수 확정가" value={fee} onChange={setFee} disabled={busy} />
            <label>콘텐츠 아이디어·조건<textarea required maxLength={5000} value={idea} onChange={e => setIdea(e.target.value)} placeholder="콘셉트·구성·소구 포인트" /></label>
            <label>가능 일정<input required maxLength={300} value={schedule} onChange={e => setSchedule(e.target.value)} placeholder="예: 10월 중순 공개 가능" /></label>
            <fieldset className="consent-fields"><legend>추가로 공유할 인증 데이터 (선택)</legend>{SHARED_DATA_OPTIONS.map(option => <label className="consent" key={option.value}><input type="checkbox" className="check" checked={shared.includes(option.value)} onChange={e => setShared(previous => e.target.checked ? [...previous, option.value] : previous.filter(item => item !== option.value))} /><span>{option.label}</span></label>)}</fieldset>
            <p className="action-consent">지원하면 {campaign.company_name}에 채널 이름·주소와 지원 내용이 공유됩니다.</p>
            <div className="form-actions"><button className="button primary" type="submit" disabled={busy}>{busy ? "지원 중…" : "지원하기"}</button></div>
          </form>
        </>}
      </article> : company ? <article className="matching-card market-detail ph-no-capture">
        <button type="button" className="button quiet market-back" disabled={listRowBusy} onClick={event => closeDetail(event.detail)}>← 목록으로</button>
        <div className="card-heading"><div><p className="eyebrow">{company.verification} · {companyReputationLabel(company.reputation)}</p><h3>{company.name}</h3></div><Badge tone="success">광고주</Badge></div>
        <dl className="detail-list">{[["예산 범위", companyBudget(company)]].map(([label, value]) => <div key={label}><dt>{label}</dt><dd className="preserve-text">{value}</dd></div>)}</dl>
        {company.website ? <a href={company.website} target="_blank" rel="noreferrer">광고주 사이트 보기 ↗</a> : null}
        {company.open_campaigns.length ? <div className="request-applicants"><h4>공개 캠페인 {company.open_campaigns.length}건</h4>
          <ul className="action-list">{company.open_campaigns.map(entry => <li key={entry.id}><div className="action-item"><span className="action-item-copy"><strong>{entry.title}</strong><small>예산 {feeRangeLabel(entry.budget_min, entry.budget_max)}</small></span><button type="button" className="button quiet" disabled={listRowBusy} onClick={event => void openCampaign(entry.id, event.detail)}>캠페인 보기</button></div></li>)}</ul>
        </div> : <p className="small-muted">현재 공개 캠페인이 없습니다. 역제안으로 먼저 협업을 제안할 수 있습니다.</p>}
        {pitched ? <div role="status" className="setup-notice notice-action"><span>역제안 상태: {company.my_pitch!.status_label} · 채팅에서 광고주와 이어서 협의하세요.</span><button className="button primary" type="button" onClick={() => onOpenThread(`offer:${company.my_pitch!.offer_id}`)}>채팅에서 이어하기</button></div> : gate !== "eligible" ? <ParticipationGuidance gate={gate} channelId={channelId || connectedChannels[0]?.id} onConnectChannel={onConnectChannel} onConfigureChannel={onConfigureChannel} onRetry={() => setProfileRetry(value => value + 1)} /> : <>
          {failedProfileCount ? <p role="status" className="setup-notice">일부 채널의 참여 상태를 확인하지 못했습니다. 확인에 성공한 채널만 선택할 수 있습니다. <button type="button" className="inline-action" onClick={() => setProfileRetry(value => value + 1)}>다시 확인</button></p> : null}
          <form className="matching-form" onSubmit={submitPitch}>
            <h4>{company.my_pitch ? "다시 역제안하기" : "이 광고주에 역제안하기"}</h4>
            <Select id="discover-pitch-channel" label="역제안 채널" value={activeChannelId} disabled={busy} onChange={setChannelId} options={eligibleChannels.map(channel => ({ value: channel.id, label: channelTitle(channel) }))} />
            <Select id="discover-pitch-ppl-type" label="PPL 유형" value={pplType} disabled={busy} onChange={setPplType} options={PPL_TYPES} />
            <ExactFeeInput label="희망 보수 확정가" value={fee} onChange={setFee} disabled={busy} />
            <label>PPL 아이디어·조건<textarea required maxLength={5000} value={idea} onChange={e => setIdea(e.target.value)} placeholder="콘셉트·구성·소구 포인트" /></label>
            <label>가능 일정<input required maxLength={300} value={schedule} onChange={e => setSchedule(e.target.value)} placeholder="예: 10월 중순 공개 가능" /></label>
            <fieldset className="consent-fields"><legend>추가로 공유할 인증 데이터 (선택)</legend>{SHARED_DATA_OPTIONS.map(option => <label className="consent" key={option.value}><input type="checkbox" className="check" checked={shared.includes(option.value)} onChange={e => setShared(previous => e.target.checked ? [...previous, option.value] : previous.filter(item => item !== option.value))} /><span>{option.label}</span></label>)}</fieldset>
            <p className="action-consent">역제안하면 {company.name}에 채널 이름·주소와 제안 내용이 공유되고 채팅방이 열립니다.</p>
            <div className="form-actions"><button className="button primary" type="submit" disabled={busy}>{busy ? "역제안 중…" : "역제안하기"}</button></div>
          </form>
        </>}
      </article> : null}
    </> : items.length ? <div className={`market-list${loading ? " is-updating" : ""}`} role="group" aria-label="협업 기회 목록" aria-busy={loading || undefined}>
      {loading ? <p role="status" className="small-muted">목록을 갱신하고 있습니다…</p> : null}
      <p className="small-muted" ref={countRef} tabIndex={-1}>협업 기회 {number(total)}건</p>
      {items.map(item => item.kind === "campaign" ? <button key={itemKey(item)} type="button" disabled={listRowBusy} data-market-key={itemKey(item)} className="market-item" onClick={event => pick(item, event.detail)}>
        <span className="market-row-main">
          <strong><Badge tone="info">캠페인</Badge> {item.campaign.title || item.campaign.brand}</strong>
          <small>{item.campaign.company_name} · {item.campaign.company_verification} · {companyReputationLabel(item.campaign.company_reputation)}</small>
        </span>
        <span className="market-row-meta">
          <span>예산 {feeRangeLabel(item.campaign.budget_min, item.campaign.budget_max)}</span>
          <span>{item.campaign.desired_ppl_type_label || "유형 미정"}</span>
          {item.campaign.my_application ? <em>지원 상태: {item.campaign.my_application.status_label}</em> : null}
        </span>
      </button> : <button key={itemKey(item)} type="button" disabled={listRowBusy} data-market-key={itemKey(item)} className="market-item" onClick={event => pick(item, event.detail)}>
        <span className="market-row-main">
          <strong><Badge tone="success">광고주</Badge> {item.company.name}</strong>
          <small>{item.company.verification} · {companyReputationLabel(item.company.reputation)}</small>
        </span>
        <span className="market-row-meta">
          <span>예산 {companyBudget(item.company)} · 공개 {item.company.open_campaigns.length}건</span>
          {item.company.my_pitch ? <em>역제안 상태: {item.company.my_pitch.status_label}</em> : null}
        </span>
      </button>)}
      <nav className="market-pagination" aria-label="탐색 페이지">
        <button className="button quiet" disabled={busy || offset === 0} onClick={() => goPage(offset - PAGE_SIZE)}>이전</button>
        <span>{Math.floor(offset / PAGE_SIZE) + 1} / {Math.max(1, Math.ceil(total / PAGE_SIZE))}</span>
        <button className="button quiet" disabled={busy || offset + PAGE_SIZE >= total} onClick={() => goPage(offset + PAGE_SIZE)}>다음</button>
      </nav>
    </div> : error ? <div className="failure-state" role="alert"><h2>목록을 불러오지 못했습니다</h2><p>잠시 후 다시 시도해 주세요.</p><div className="empty-actions"><button className="button primary" onClick={() => setRetry(previous => previous + 1)}>다시 불러오기</button></div></div> : <EmptyState title="조건에 맞는 협업 기회가 없습니다" description={offset > 0 ? undefined : "새 캠페인과 광고주가 등록되면 이곳에 표시됩니다."} actions={offset > 0 ? <button className="button quiet" onClick={() => goPage(0)}>첫 페이지로</button> : undefined} />}
  </section>;
}
