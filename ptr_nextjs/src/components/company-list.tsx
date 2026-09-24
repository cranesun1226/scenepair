"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { channelTitle, number, type Channel } from "@/lib/creator-api";
import { collaborationGate, type CollaborationCheck } from "@/lib/collaboration-eligibility";
import { directoryActionStarted, directoryExternalOpened } from "@/lib/directory-analytics";
import { safeExternalUrl } from "@/lib/external-links";
import { DISCOVER_PARAM_KEYS, currentMarketParams, readMarketParams, serializeMarketParams, writeMarketParams, type MarketUrlState } from "@/lib/market-params";
import { matchingApi, type Collaboration, type CompanyListItem, type DirectoryCompany, type MarketCampaign, type Offer } from "@/lib/matching-api";
import { PPL_TYPES, feeRangeLabel } from "@/lib/matching-options";
import { SHARED_DATA_OPTIONS, companyReputationLabel, validateApplicationInput, validatePitchInput } from "@/lib/safety";
import { isOpenOfferRef } from "@/lib/thread-format";
import { ExactFeeInput } from "./fee-exact";
import { FeeRangePicker, type FeeRange } from "./fee-range";
import { Chips, EmptyState, Modal, SectionHeader, Select } from "./ui";

const PAGE_SIZE = 20;
const ORDERINGS = [{ value: "recent", label: "최근 공개 순" }, { value: "budget_desc", label: "예산 높은 순" }];
type Action = { kind: "apply"; company: CompanyListItem; campaign: MarketCampaign } | { kind: "pitch"; company: CompanyListItem };

function ParticipationGuidance({ gate, channelId, onConnectChannel, onConfigureChannel, onRetry }: {
  gate: ReturnType<typeof collaborationGate>; channelId?: string; onConnectChannel: () => void;
  onConfigureChannel: (id: string) => void; onRetry: () => void;
}) {
  if (gate === "connect") return <p className="setup-notice">지원하려면 먼저 YouTube 채널을 연결해 주세요. <button type="button" className="inline-action" onClick={onConnectChannel}>채널 연결로 이동</button></p>;
  if (gate === "checking") return <p role="status" className="setup-notice">채널의 매칭 참여 상태를 확인하고 있습니다…</p>;
  if (gate === "error") return <p role="alert" className="setup-notice">매칭 참여 상태를 확인하지 못했습니다. <button type="button" className="inline-action" onClick={onRetry}>다시 확인</button>{channelId ? <> · <button type="button" className="inline-action" onClick={() => onConfigureChannel(channelId)}>채널 조건 설정</button></> : null}</p>;
  if (gate === "setup" && channelId) return <p className="setup-notice">연결된 채널의 매칭 참여 조건을 저장해야 지원·역제안을 보낼 수 있습니다. <button type="button" className="inline-action" onClick={() => onConfigureChannel(channelId)}>채널 조건 설정</button></p>;
  return null;
}

export function CompanyList({ channels, csrf, onChanged, onOpenThread, onConnectChannel, onConfigureChannel }: { channels: Channel[]; csrf: string; onChanged: () => Promise<void>; onOpenThread: (id: string) => void; onConnectChannel: () => void; onConfigureChannel: (id: string) => void }) {
  const sectionRef = useRef<HTMLElement>(null);
  const countRef = useRef<HTMLParagraphElement>(null);
  const pageTurnRef = useRef(false);
  const scrolledHighlight = useRef(0);
  const pitchAttempt = useRef<{ payload: string; key: string } | null>(null);
  const [initial] = useState(() => typeof window === "undefined" ? null : readMarketParams(new URLSearchParams(window.location.search), ORDERINGS.map(item => item.value), "recent", PPL_TYPES.map(item => item.value)));
  const [keyword, setKeyword] = useState(initial?.keyword || "");
  const [appliedKeyword, setAppliedKeyword] = useState(initial?.keyword || "");
  const [budgetRange, setBudgetRange] = useState<FeeRange>({ min: initial?.min || "", max: initial?.max || "" });
  const [pplFilter, setPplFilter] = useState<string[]>(initial?.ppl || []);
  const [ordering, setOrdering] = useState(initial?.ordering || "recent");
  const [hideContacted, setHideContacted] = useState(initial?.hideContacted || false);
  const [offset, setOffset] = useState(((initial?.page || 1) - 1) * PAGE_SIZE);
  const [companies, setCompanies] = useState<CompanyListItem[]>([]);
  const [legacyCompany, setLegacyCompany] = useState<CompanyListItem | null>(null);
  const [highlightId, setHighlightId] = useState(0);
  const [total, setTotal] = useState(0);
  const [expanded, setExpanded] = useState<Record<number, { rows: MarketCampaign[]; total: number; loading: boolean; error: string }>>({});
  const [loading, setLoading] = useState(true);
  const [retry, setRetry] = useState(0);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const [successOffer, setSuccessOffer] = useState("");
  const [action, setAction] = useState<Action | null>(null);
  const [busy, setBusy] = useState(false);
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
    if (budgetRange.min) params.set("budget_min", budgetRange.min);
    if (budgetRange.max) params.set("budget_max", budgetRange.max);
    for (const code of pplFilter) params.append("ppl_type", code);
    if (hideContacted) params.set("hide_contacted", "1");
    const result = await matchingApi<{ companies: CompanyListItem[]; total: number }>(`matching/companies/?${params}`, undefined, undefined, signal);
    if (signal?.aborted) return;
    setCompanies(result.companies); setTotal(result.total);
  }, [appliedKeyword, budgetRange, pplFilter, ordering, hideContacted, offset]);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true); setError("");
    void reload(controller.signal).catch(e => { if (!controller.signal.aborted) setError((e as Error).message); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [reload, retry]);

  const connectedChannels = channels.filter(item => item.status === "CONNECTED");
  const connectedIds = connectedChannels.map(item => item.id);
  const connectedKey = JSON.stringify(connectedIds);
  useEffect(() => {
    const ids = JSON.parse(connectedKey) as string[];
    setProfileChecks(Object.fromEntries(ids.map(id => [id, { status: "checking" as const }])));
    if (!ids.length) return;
    const controller = new AbortController();
    void Promise.all(ids.map(async id => {
      try {
        const result = await matchingApi<{ profile: Collaboration }>(`matching/channels/${id}/profile/`, undefined, undefined, controller.signal);
        return [id, { status: "ready", eligible: result.profile.eligible }] as const;
      } catch { return [id, { status: "error" }] as const; }
    })).then(entries => { if (!controller.signal.aborted) setProfileChecks(Object.fromEntries(entries)); });
    return () => controller.abort();
  }, [connectedKey, profileRetry]);
  const checks = connectedChannels.map(item => profileChecks[item.id] || { status: "checking" as const });
  const gate = collaborationGate(connectedChannels.length, checks);
  const eligibleChannels = connectedChannels.filter(item => profileChecks[item.id]?.status === "ready" && profileChecks[item.id]?.eligible === true);
  const eligibleIds = eligibleChannels.map(item => item.id);
  const activeChannelId = eligibleIds.includes(channelId) ? channelId : eligibleIds[0] || "";
  const failedProfileCount = checks.filter(item => item.status === "error").length;

  const filterSync = useRef<{ filters: string; offset: number } | null>(null);
  useEffect(() => {
    const state: MarketUrlState = { keyword: appliedKeyword, ppl: pplFilter, min: budgetRange.min, max: budgetRange.max, ordering, hideContacted, page: Math.floor(offset / PAGE_SIZE) + 1, campaign: "" };
    const filters = serializeMarketParams(state, "recent", false, DISCOVER_PARAM_KEYS);
    const previous = filterSync.current;
    filterSync.current = { filters, offset };
    const url = new URL(window.location.href);
    if (currentMarketParams(url.searchParams, DISCOVER_PARAM_KEYS) === serializeMarketParams(state, "recent", true, DISCOVER_PARAM_KEYS)) return;
    writeMarketParams(url, state, "recent", DISCOVER_PARAM_KEYS);
    if (previous && previous.filters === filters && previous.offset !== offset) window.history.pushState(null, "", url);
    else window.history.replaceState(null, "", url);
  }, [appliedKeyword, pplFilter, budgetRange, ordering, hideContacted, offset]);
  useEffect(() => {
    const sync = () => {
      const state = readMarketParams(new URLSearchParams(window.location.search), ORDERINGS.map(item => item.value), "recent", PPL_TYPES.map(item => item.value));
      setKeyword(state.keyword); setAppliedKeyword(state.keyword);
      setPplFilter(previous => JSON.stringify(previous) === JSON.stringify(state.ppl) ? previous : state.ppl);
      setBudgetRange(previous => previous.min === state.min && previous.max === state.max ? previous : { min: state.min, max: state.max });
      setOrdering(state.ordering); setHideContacted(state.hideContacted); setOffset((state.page - 1) * PAGE_SIZE);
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
        .find(item => item.dataset.marketKey === String(highlightId));
      if (card) { card.scrollIntoView({ block: "center" }); scrolledHighlight.current = highlightId; }
    });
    return () => cancelAnimationFrame(frame);
  }, [highlightId, loading, companies, legacyCompany]);

  useEffect(() => {
    const legacy = new URL(window.location.href).searchParams.get("opportunity");
    if (!legacy) return;
    const controller = new AbortController();
    void (async () => {
      try {
        let companyId: number;
        let campaign: MarketCampaign | null = null;
        if (legacy.startsWith("campaign:")) {
          const result = await matchingApi<{ campaign: MarketCampaign }>(`matching/campaigns/${encodeURIComponent(legacy.slice(9))}/`, undefined, undefined, controller.signal);
          campaign = result.campaign; companyId = campaign.company_id;
        } else if (legacy.startsWith("company:")) companyId = Number(legacy.slice(8));
        else throw new Error("이전 탐색 링크의 형식을 확인해 주세요.");
        if (!Number.isSafeInteger(companyId) || companyId <= 0) throw new Error("이전 탐색 링크의 광고주를 찾지 못했습니다.");
        const [companyResult, campaignResult] = await Promise.all([
          matchingApi<{ company: DirectoryCompany }>(`matching/companies/${companyId}/`, undefined, undefined, controller.signal),
          matchingApi<{ campaigns: MarketCampaign[]; total: number }>(`matching/companies/${companyId}/campaigns/?limit=${PAGE_SIZE}&offset=0`, undefined, undefined, controller.signal),
        ]);
        if (controller.signal.aborted) return;
        const company: CompanyListItem = { ...companyResult.company, open_campaign_count: campaignResult.total, matching_campaign_count: campaignResult.total, open_campaigns: campaignResult.campaigns.slice(0, 2) };
        setLegacyCompany(company); setHighlightId(companyId);
        if (campaign) setExpanded(previous => ({ ...previous, [companyId]: { rows: campaignResult.campaigns, total: campaignResult.total, loading: false, error: "" } }));
      } catch (e) { if (!controller.signal.aborted) setError((e as Error).message); }
      finally { if (!controller.signal.aborted) { const url = new URL(window.location.href); url.searchParams.delete("opportunity"); window.history.replaceState(null, "", url); } }
    })();
    return () => controller.abort();
  }, []);

  function resetPage() { setOffset(0); setLegacyCompany(null); setHighlightId(0); setExpanded({}); }
  function goPage(next: number) { pageTurnRef.current = true; setOffset(Math.max(0, next)); setExpanded({}); sectionRef.current?.scrollIntoView({ block: "start" }); }
  async function expand(company: CompanyListItem, more = false) {
    const current = expanded[company.id];
    if (current?.loading) return;
    if (current && !more) { setExpanded(previous => { const next = { ...previous }; delete next[company.id]; return next; }); return; }
    const prior = more ? current?.rows || [] : [];
    setExpanded(previous => ({ ...previous, [company.id]: { rows: prior, total: current?.total || company.open_campaign_count, loading: true, error: "" } }));
    try {
      const result = await matchingApi<{ campaigns: MarketCampaign[]; total: number }>(`matching/companies/${company.id}/campaigns/?limit=${PAGE_SIZE}&offset=${prior.length}`);
      setExpanded(previous => ({ ...previous, [company.id]: { rows: [...prior, ...result.campaigns], total: result.total, loading: false, error: "" } }));
    } catch (e) { setExpanded(previous => ({ ...previous, [company.id]: { rows: prior, total: current?.total || company.open_campaign_count, loading: false, error: (e as Error).message } })); }
  }
  function openAction(next: Action) {
    setAction(next); setFee(""); setPplType(next.kind === "apply" ? next.campaign.desired_ppl_type || "" : ""); setIdea(""); setSchedule(""); setShared([]); setError("");
    directoryActionStarted(next.kind);
  }
  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (!action || busy) return;
    if (!eligibleIds.includes(activeChannelId)) { setError("채널의 매칭 참여 조건을 확인해 주세요."); return; }
    const amount = fee === "" ? NaN : Number(fee);
    const invalid = action.kind === "apply"
      ? validateApplicationInput({ fee: amount, pplType, idea, schedule, sharedFields: shared })
      : validatePitchInput({ channelId: activeChannelId, fee: amount, pplType, idea, schedule, sharedFields: shared });
    if (invalid) { setError(invalid); return; }
    setBusy(true); setError(""); setSuccess("");
    try {
      const payload = { channel_id: activeChannelId, creator_fee: amount, ppl_type: pplType, idea: idea.trim(), available_schedule: schedule.trim(), shared_fields: shared };
      let result: { offer: Offer };
      if (action.kind === "apply") result = await matchingApi<{ offer: Offer }>(`matching/campaigns/${action.campaign.id}/apply/`, csrf, payload);
      else {
        const fingerprint = JSON.stringify({ companyId: action.company.id, ...payload });
        if (pitchAttempt.current?.payload !== fingerprint) pitchAttempt.current = { payload: fingerprint, key: crypto.randomUUID() };
        result = await matchingApi<{ offer: Offer }>(`matching/companies/${action.company.id}/pitch/`, csrf, { ...payload, client_key: pitchAttempt.current.key });
        pitchAttempt.current = null;
      }
      const wasApply = action.kind === "apply";
      setAction(null); setSuccess(wasApply ? "캠페인에 지원했습니다. 광고주가 검토하면 채팅에서 이어서 협의합니다." : "광고주에 역제안을 보냈습니다. 채팅에서 조건을 협의할 수 있습니다.");
      setSuccessOffer(result.offer.id); setExpanded({}); await Promise.allSettled([reload(), onChanged()]);
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  const visible = legacyCompany && !companies.some(item => item.id === legacyCompany.id) ? [legacyCompany, ...companies] : companies;
  return <section ref={sectionRef} className="creator-market directory" aria-label="탐색">
    <SectionHeader title="광고주 탐색" description="광고주 사이트에서 회사를 확인하고, 공개 캠페인 지원이나 역제안을 이 목록에서 시작할 수 있습니다." />
    <form className="market-filters" role="search" aria-label="검색 조건" onSubmit={event => { event.preventDefault(); setAppliedKeyword(keyword); resetPage(); }}>
      <div className="market-keyword-search"><label className="filter-keyword">검색<input value={keyword} maxLength={120} onChange={event => setKeyword(event.target.value)} placeholder="광고주·브랜드·캠페인" /></label><button className="button quiet" type="submit">검색</button></div>
      <details className="market-filter-options"><summary className="button quiet">필터{pplFilter.length + Number(!!budgetRange.min || !!budgetRange.max) + Number(hideContacted) ? ` · ${pplFilter.length + Number(!!budgetRange.min || !!budgetRange.max) + Number(hideContacted)}개 적용` : ""}</summary><div className="market-filter-body"><div className="chip-field"><Chips label="희망 PPL 유형" options={PPL_TYPES} values={pplFilter} onChange={value => { setPplFilter(value); resetPage(); }} />{pplFilter.length ? <button type="button" className="inline-action" onClick={() => { setPplFilter([]); resetPage(); }}>전체</button> : null}</div><FeeRangePicker label="예산 범위" value={budgetRange} resetLabel="전체" onChange={value => { setBudgetRange(value); resetPage(); }} /><label className="consent"><input type="checkbox" className="check" checked={hideContacted} onChange={event => { setHideContacted(event.target.checked); resetPage(); }} /><span>진행 중 제외</span></label></div></details>
      <Select id="discover-ordering" label="정렬" value={ordering} onChange={value => { setOrdering(value); resetPage(); }} options={ORDERINGS} />
    </form>
    {error && !action ? <div role="alert" className="notice">{error}</div> : null}
    {success ? <div role="status" className="success-notice notice-action"><span>{success}</span>{successOffer ? <button className="button primary" type="button" onClick={() => onOpenThread(`offer:${successOffer}`)}>채팅에서 이어하기</button> : null}</div> : null}
    {!visible.length && loading ? <p role="status">광고주를 불러오고 있습니다…</p> : visible.length ? <div className={`market-list directory-list${loading ? " is-updating" : ""}`} role="group" aria-label="광고주 목록" aria-busy={loading || undefined}>
      {loading ? <p role="status" className="small-muted">목록을 갱신하고 있습니다…</p> : null}<p className="small-muted" ref={countRef} tabIndex={-1}>광고주 {number(total)}곳{legacyCompany && !companies.some(item => item.id === legacyCompany.id) ? " · 이전 링크의 광고주 표시 중" : ""}</p>
      {visible.map(company => {
        const url = safeExternalUrl(company.website);
        const state = expanded[company.id];
        const campaigns = state ? state.rows : company.open_campaigns;
        return <article key={company.id} className={`directory-card${highlightId === company.id ? " directory-card--highlight" : ""}`} data-market-key={company.id}>
          <div className="directory-card-head"><div><h3>{url ? <a href={url} target="_blank" rel="noopener noreferrer" onClick={() => directoryExternalOpened("business")}>{company.name} <span aria-hidden="true">↗</span></a> : company.name}</h3><p className="small-muted">{company.verification} · {companyReputationLabel(company.reputation)}</p></div><span className="directory-card-context">공개 캠페인 {company.open_campaign_count}건</span></div>
          <p className="directory-card-stats">공개 예산 {feeRangeLabel(company.budget_min, company.budget_max) || "협의"}{company.matching_campaign_count !== company.open_campaign_count ? ` · 현재 조건에 맞는 캠페인 ${company.matching_campaign_count}건` : ""}</p>
          {company.open_campaign_count ? <div className="directory-campaigns">
            <h4>공개 캠페인</h4>
            {campaigns.length ? <ul>{campaigns.map(campaign => <li key={campaign.id}>
              <div className="directory-campaign-head"><div><strong>{campaign.title || campaign.brand}</strong><small>예산 {feeRangeLabel(campaign.budget_min, campaign.budget_max) || "협의"} · {campaign.desired_ppl_type_label || "PPL 유형 협의"}</small></div>
                {isOpenOfferRef(campaign.my_application) ? <button className="button quiet" type="button" onClick={() => onOpenThread(`offer:${campaign.my_application!.offer_id}`)}>채팅에서 이어하기</button> : <button className="button quiet" type="button" onClick={() => openAction({ kind: "apply", company, campaign })}>지원하기</button>}
              </div>
              <details className="directory-campaign-details"><summary>목표·일정·조건 보기</summary>
                <dl className="detail-list">{[["목표", campaign.objective], ["대상", campaign.audience], ["일정", campaign.schedule], ["산출물·필수 메시지", campaign.deliverables], ["활용 권리", campaign.rights], ["수정 횟수", `${campaign.revisions}회`]].map(([label, value]) => <div key={label}><dt>{label}</dt><dd className="preserve-text">{value}</dd></div>)}</dl>
                {safeExternalUrl(campaign.product_url) ? <a href={safeExternalUrl(campaign.product_url)!} target="_blank" rel="noopener noreferrer">제품 사이트 보기 ↗</a> : null}
              </details>
              {campaign.my_application ? <small className="directory-status">지원 상태: {campaign.my_application.status_label}</small> : null}
            </li>)}</ul> : <p className="small-muted">캠페인을 불러오고 있습니다…</p>}
            {company.open_campaign_count > 2 || state ? <div className="directory-more"><button className="button quiet" type="button" disabled={state?.loading} onClick={() => void expand(company, !!state && state.rows.length < state.total)}>{state ? state.rows.length < state.total ? "캠페인 더 보기" : "캠페인 접기" : `전체 ${company.open_campaign_count}건 보기`}</button>{state?.loading ? <span role="status">불러오는 중…</span> : null}{state?.error ? <span role="alert">{state.error} <button className="inline-action" type="button" onClick={() => void expand(company, true)}>다시 시도</button></span> : null}</div> : null}</div> : <p className="small-muted">현재 공개 캠페인이 없습니다. 역제안으로 먼저 협업을 제안할 수 있습니다.</p>}
          <div className="directory-card-actions">{isOpenOfferRef(company.my_pitch) ? <><span className="small-muted">역제안 상태: {company.my_pitch!.status_label}</span><button className="button quiet" type="button" onClick={() => onOpenThread(`offer:${company.my_pitch!.offer_id}`)}>채팅에서 이어하기</button></> : <button className="button primary" type="button" onClick={() => openAction({ kind: "pitch", company })}>이 광고주에 역제안</button>}{!url ? <span className="small-muted">사이트 주소 확인 중</span> : null}</div>
        </article>;
      })}
      <nav className="market-pagination" aria-label="탐색 페이지"><button className="button quiet" disabled={offset === 0 || busy} onClick={() => goPage(offset - PAGE_SIZE)}>이전</button><span>{Math.floor(offset / PAGE_SIZE) + 1} / {Math.max(1, Math.ceil(total / PAGE_SIZE))}</span><button className="button quiet" disabled={offset + PAGE_SIZE >= total || busy} onClick={() => goPage(offset + PAGE_SIZE)}>다음</button></nav>
    </div> : error ? <div className="failure-state" role="alert"><h2>목록을 불러오지 못했습니다</h2><button className="button primary" onClick={() => setRetry(value => value + 1)}>다시 불러오기</button></div> : <EmptyState title="조건에 맞는 광고주가 없습니다" actions={offset > 0 ? <button className="button quiet" onClick={() => goPage(0)}>첫 페이지로</button> : undefined} />}
    {action ? <Modal title={action.kind === "apply" ? `${action.campaign.title || action.campaign.brand} 지원하기` : `${action.company.name}에 역제안하기`} onClose={() => { if (!busy) { setAction(null); setError(""); } }}>
      {error ? <p role="alert" className="notice">{error}</p> : null}
      {gate !== "eligible" ? <ParticipationGuidance gate={gate} channelId={connectedIds[0]} onConnectChannel={onConnectChannel} onConfigureChannel={onConfigureChannel} onRetry={() => setProfileRetry(value => value + 1)} /> : <>
        {failedProfileCount ? <p role="status" className="setup-notice">일부 채널 상태를 확인하지 못했습니다. <button type="button" className="inline-action" onClick={() => setProfileRetry(value => value + 1)}>다시 확인</button></p> : null}
        <form className="matching-form" onSubmit={submit}><Select id="discover-action-channel" label={action.kind === "apply" ? "지원 채널" : "역제안 채널"} value={activeChannelId} disabled={busy} onChange={setChannelId} options={eligibleChannels.map(item => ({ value: item.id, label: channelTitle(item) }))} /><Select id="discover-action-ppl" label="PPL 유형" value={pplType} disabled={busy} onChange={setPplType} options={PPL_TYPES} /><ExactFeeInput label="희망 보수 확정가" value={fee} onChange={setFee} disabled={busy} /><label>콘텐츠 아이디어·조건<textarea required maxLength={5000} value={idea} onChange={event => setIdea(event.target.value)} placeholder="콘셉트·구성·소구 포인트" /></label><label>가능 일정<input required maxLength={300} value={schedule} onChange={event => setSchedule(event.target.value)} placeholder="예: 10월 중순 공개 가능" /></label><fieldset className="consent-fields"><legend>추가로 공유할 인증 데이터 (선택)</legend>{SHARED_DATA_OPTIONS.map(option => <label className="consent" key={option.value}><input type="checkbox" className="check" checked={shared.includes(option.value)} onChange={event => setShared(previous => event.target.checked ? [...previous, option.value] : previous.filter(item => item !== option.value))} /><span>{option.label}</span></label>)}</fieldset><p className="action-consent">{action.kind === "apply" ? "지원하면" : "역제안하면"} {action.company.name}에 채널 이름·주소와 제안 내용이 공유됩니다.</p><div className="form-actions"><button className="button primary" type="submit" disabled={busy}>{busy ? "보내는 중…" : action.kind === "apply" ? "지원하기" : "역제안하기"}</button></div></form>
      </>}
    </Modal> : null}
  </section>;
}
