"use client";

import { useEffect, useRef, useState } from "react";
import { channelTitle, number, type Channel } from "@/lib/creator-api";
import { matchingApi, type Collaboration, type CompanyDirectoryItem, type MarketCampaign } from "@/lib/matching-api";
import { parseCompanyRegistrationParam } from "@/lib/market-params";
import { directoryExternalOpened } from "@/lib/directory-analytics";
import { PPL_TYPES, feeRangeLabel } from "@/lib/matching-options";
import { safeExternalUrl } from "@/lib/external-links";
import { companyReputationLabel } from "@/lib/safety";
import { FeeRangePicker } from "./fee-range";
import { Chips, EmptyState, SectionHeader, Select } from "./ui";
import { DiscoveryAmount, DiscoveryFilterSummary, DiscoveryIdentity, DiscoveryPagination, DiscoveryRow, discoveryParams, openDiscoveryChat, useDiscoveryFilters, useDiscoveryPosition } from "./discovery-shared";

const ORDERINGS = [{ value: "recent", label: "최근 공개 순" }, { value: "budget_desc", label: "예산 높은 순" }];
const REGISTRATIONS = [{ value: "all", label: "전체" }, { value: "registered", label: "가입 광고주" }, { value: "external", label: "미가입 기업" }];
type Props = { channels: Channel[]; selectedChannel?: string; csrf: string; onChanged: () => Promise<void>; onOpenThread: (id: string) => void; onConnectChannel: () => void; onConfigureChannel: (id: string) => void };

export function CompanyList({ channels, selectedChannel, onOpenThread, onConnectChannel, onConfigureChannel }: Props) {
  const { filters, update } = useDiscoveryFilters(ORDERINGS, "recent", "creator");
  const [filtersOpen, setFiltersOpen] = useState(false);
  const [keyword, setKeyword] = useState(filters.keyword);
  const [campaigns, setCampaigns] = useState<MarketCampaign[]>([]);
  const [companies, setCompanies] = useState<CompanyDirectoryItem[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  const [expanded, setExpanded] = useState("");
  const [eligible, setEligible] = useState<string[]>([]);
  const [checking, setChecking] = useState(true);
  const [profileError, setProfileError] = useState(false);
  const channelId = filters.sender || selectedChannel || "";
  const countRef = useRef<HTMLParagraphElement>(null);
  const sectionRef = useRef<HTMLElement>(null);
  const pageTurn = useRef(false);
  const channelKey = JSON.stringify(channels.filter(item => item.status === "CONNECTED").map(item => item.id));
  const activeChannel = eligible.includes(channelId) ? channelId : eligible.includes(selectedChannel || "") ? selectedChannel! : eligible[0] || "";
  useEffect(() => setKeyword(filters.keyword), [filters.keyword]);
  useEffect(() => {
    const controller = new AbortController();
    setChecking(true); setProfileError(false);
    const ids = JSON.parse(channelKey) as string[];
    void Promise.allSettled(ids.map(id => matchingApi<{ profile: Collaboration }>(`matching/channels/${id}/profile/`, undefined, undefined, controller.signal))).then(results => {
      if (controller.signal.aborted) return;
      setEligible(ids.filter((_, i) => results[i].status === "fulfilled" && (results[i] as PromiseFulfilledResult<{ profile: Collaboration }>).value.profile.eligible));
      setProfileError(results.some(item => item.status === "rejected"));
      setChecking(false);
    });
    return () => controller.abort();
  }, [channelKey, retry]);
  const params = discoveryParams(filters, "creator");
  if (activeChannel) params.set("channel_id", activeChannel);
  const legacy = typeof window === "undefined" ? "" : new URLSearchParams(window.location.search).get("opportunity") || "";
  const view = legacy.startsWith("company:") ? "company" : filters.view;
  if (legacy.startsWith("campaign:")) params.set("campaign_id", legacy.slice(9));
  if (legacy.startsWith("company:")) params.set("company_id", legacy.slice(8));
  if (view === "campaign") params.set("kind", "campaign");
  else params.set("registration", legacy.startsWith("company:") ? "registered" : filters.registration);
  const query = params.toString();
  useEffect(() => {
    const controller = new AbortController();
    setLoading(true); setError("");
    const fetchRows = async () => {
      if (view === "campaign") {
        const result = await matchingApi<{ items: { campaign: MarketCampaign }[]; total: number }>(`matching/discover/?${query}`, undefined, undefined, controller.signal);
        if (!controller.signal.aborted) { setCampaigns(result.items.map(item => item.campaign)); setCompanies([]); setTotal(result.total); }
      } else {
        const result = await matchingApi<{ items: CompanyDirectoryItem[]; total: number }>(`matching/company-directory/?${query}`, undefined, undefined, controller.signal);
        if (!controller.signal.aborted) { setCompanies(result.items); setCampaigns([]); setTotal(result.total); }
      }
    };
    void fetchRows().catch(e => { if (!controller.signal.aborted) setError(e.message); }).finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [query, view, retry]);
  useDiscoveryPosition(loading, setExpanded);
  useEffect(() => { if (!loading && pageTurn.current) { pageTurn.current = false; countRef.current?.focus({ preventScroll: true }); } }, [loading]);
  function reset() { setKeyword(""); setExpanded(""); update({ keyword: "", ppl: [], min: "", max: "", hideContacted: false, ages: [], gender: "all", company: "", registration: "all" }); }
  function goPage(page: number) { setExpanded(""); pageTurn.current = true; update({ page }, true); sectionRef.current?.scrollIntoView({ block: "start" }); }
  const extraCount = Number(!!filters.min || !!filters.max) + Number(filters.hideContacted);
  const rowsPresent = view === "campaign" ? campaigns.length > 0 : companies.length > 0;
  const chatDisabled = loading || !!error || checking || !activeChannel;
  return <section ref={sectionRef} className="creator-market discovery" aria-label="탐색">
    <SectionHeader title="광고주 탐색" />
    <div className="discovery-heading-tools"><div className="discovery-views" role="group" aria-label="탐색 보기">{([['campaign', '캠페인'], ['company', '광고주']] as const).map(([key, label]) => <button key={key} type="button" aria-pressed={view === key} onClick={() => { setExpanded(""); update({ view: key, company: "" }); }}>{label}</button>)}</div>{eligible.length > 1 ? <Select id="discover-channel" label="문의 채널" hideLabel value={activeChannel} onChange={sender => update({ sender })} options={channels.filter(item => eligible.includes(item.id)).map(item => ({ value: item.id, label: channelTitle(item) }))} /> : null}</div>
    <form className="discovery-toolbar" role="search" aria-label="검색 조건" onSubmit={event => { event.preventDefault(); setExpanded(""); update({ keyword }); }}>
      <div className="market-keyword-search"><label className="filter-keyword"><span className="sr-only">검색</span><input value={keyword} maxLength={120} onChange={event => setKeyword(event.target.value)} placeholder={view === "campaign" ? "캠페인·브랜드·광고주 검색" : "광고주 검색"} /></label><button className="button quiet" type="submit">검색</button></div>
      <Select id="discover-ordering" label="정렬" hideLabel value={filters.ordering} onChange={ordering => update({ ordering })} options={ORDERINGS} />
      {view === "company" ? <Select id="discover-registration" label="가입 여부" hideLabel value={filters.registration} onChange={registration => { setExpanded(""); update({ registration: parseCompanyRegistrationParam(registration) }); }} options={REGISTRATIONS} /> : null}
      <button type="button" className="button quiet filter-toggle" aria-expanded={filtersOpen} aria-controls="discovery-filter-panel" onClick={() => setFiltersOpen(previous => !previous)}>필터{extraCount ? ` · ${extraCount}` : ""}<span className="disclosure-caret" aria-hidden="true">⌄</span></button>
    </form>
    {filtersOpen ? <div id="discovery-filter-panel" className="discovery-filter-panel"><div className="discovery-filter-body"><FeeRangePicker label="예산 범위" value={{ min: filters.min, max: filters.max }} resetLabel="전체" onChange={range => update(range)} /><label className="consent"><input type="checkbox" className="check" checked={filters.hideContacted} onChange={event => update({ hideContacted: event.target.checked })} /><span>진행 중 제외</span></label></div></div> : null}
    <div className="discovery-types"><button className={`chip${filters.ppl.length ? "" : " active"}`} type="button" aria-pressed={!filters.ppl.length} onClick={() => update({ ppl: [] })}>전체</button><Chips label="PPL 유형" options={PPL_TYPES} values={filters.ppl} onChange={ppl => update({ ppl })} /></div>
    <DiscoveryFilterSummary filters={filters} onReset={reset} />
    {view === "company" ? <p className="small-muted directory-explanation">미가입 기업은 운영팀이 공개된 광고 이력을 조사해 등록한 기업입니다. 현재 광고 집행이나 협업 의사가 확인된 것은 아닙니다.{filters.ppl.length || filters.min || filters.max ? " 예산·PPL 조건은 공개 캠페인이 있는 가입 광고주에만 적용됩니다." : ""}</p> : null}
    {!checking && !activeChannel && !(view === "company" && filters.registration === "external") ? <p className="setup-notice">{profileError ? <>채널 참여 상태를 확인하지 못했습니다. <button className="inline-action" onClick={() => setRetry(v => v + 1)}>다시 확인</button></> : channels.some(item => item.status === "CONNECTED") ? <>문의하려면 협업 조건을 등록해 주세요. <button className="inline-action" onClick={() => onConfigureChannel(channels.find(item => item.status === "CONNECTED")!.id)}>협업 조건 등록</button></> : <>문의하려면 YouTube 채널을 연결해 주세요. <button className="inline-action" onClick={onConnectChannel}>채널 연결</button></>}</p> : null}
    <p className="discovery-count" ref={countRef} tabIndex={-1}>{view === "campaign" ? `캠페인 ${number(total)}건` : `광고주 ${number(total)}곳`}{loading ? <span role="status"> · 불러오는 중…</span> : null}</p>
    {error ? <div className="notice" role="alert">{error} <button className="inline-action" onClick={() => setRetry(v => v + 1)}>다시 불러오기</button></div> : null}
    <div className="discovery-list" role="group" aria-label={view === "campaign" ? "캠페인 목록" : "광고주 목록"} aria-busy={loading}>
      {view === "campaign" ? campaigns.map(campaign => {
        const open = expanded === campaign.id;
        return <DiscoveryRow key={campaign.id} className={`discovery-row campaign-row${open ? " expanded" : ""}`} itemKey={campaign.id}>
          <div className="discovery-row-main"><DiscoveryIdentity name={campaign.company_name} image={campaign.company_logo_url} href={safeExternalUrl(campaign.company_website)} company /><h3 title={campaign.title || campaign.brand}>{campaign.title || campaign.brand}</h3><p className="discovery-description">{campaign.objective} · {campaign.schedule || "일정 협의"}</p></div>
          <div className="discovery-price"><span className="discovery-type">{campaign.desired_ppl_type_label || "유형 협의"}</span><DiscoveryAmount label={feeRangeLabel(campaign.budget_min, campaign.budget_max) || "예산 협의"} /><small>캠페인 예산</small></div>
          <div className="discovery-actions"><button className="button quiet" type="button" aria-expanded={open} aria-controls={`conditions-${campaign.id}`} onClick={() => setExpanded(open ? "" : campaign.id)}>조건 {open ? "접기" : "보기"}</button><button className="button primary" disabled={chatDisabled} onClick={() => openDiscoveryChat({ channel_id: activeChannel, campaign_id: campaign.id, ppl_type: campaign.desired_ppl_type }, campaign.contact_thread, onOpenThread, expanded)}>{campaign.contact_thread ? "대화 이어가기" : "채팅하기"}</button></div>
          {open ? <div id={`conditions-${campaign.id}`} className="discovery-expanded"><dl className="detail-list">{[["목표", campaign.objective], ["대상", campaign.audience], ["일정", campaign.schedule], ["산출물·필수 메시지", campaign.deliverables], ["활용 권리", campaign.rights], ["수정 횟수", `${campaign.revisions}회`]].map(([label, value]) => <div key={label}><dt>{label}</dt><dd className="preserve-text">{value || "협의"}</dd></div>)}</dl>{safeExternalUrl(campaign.product_url) ? <a className="discovery-product" href={safeExternalUrl(campaign.product_url)!} target="_blank" rel="noopener noreferrer">제품 사이트 ↗</a> : null}</div> : null}
        </DiscoveryRow>;
      }) : companies.map(item => {
        const key = `${item.kind}:${item.company.id}`;
        if (item.kind === "external") {
          const company = item.company;
          const open = expanded === key;
          return <article key={key} className={`discovery-row company-row external-company-row${open ? " expanded" : ""}`} data-market-key={company.id}>
            <div className="discovery-row-main"><DiscoveryIdentity name={company.name} image={company.logo_url} href={safeExternalUrl(company.website)} company subtitle="미가입 기업" />{company.description ? <p className="discovery-description">{company.description}</p> : null}</div>
            <div className="discovery-price"><button className="inline-action" type="button" aria-expanded={open} aria-controls={`evidence-${company.id}`} onClick={() => setExpanded(open ? "" : key)}>광고 근거 {open ? "접기" : "보기"}</button><small>광고 이력 확인 {company.last_checked_on?.replaceAll("-", ".")}</small></div>
            <div className="discovery-actions">{safeExternalUrl(company.website) ? <a className="button primary" aria-label={`${company.name} 기업 사이트 방문`} href={safeExternalUrl(company.website)!} target="_blank" rel="noopener noreferrer" onClick={() => directoryExternalOpened("business")}>사이트 방문 ↗</a> : null}</div>
            {open ? <div id={`evidence-${company.id}`} className="discovery-expanded"><ul className="directory-evidence">{company.evidence.map((evidence, index) => <li key={`${evidence.url}:${index}`}><a href={safeExternalUrl(evidence.url) || undefined} target="_blank" rel="noopener noreferrer">{evidence.source_label} ↗</a><span>확인 {evidence.checked_on.replaceAll("-", ".")}</span></li>)}</ul></div> : null}
          </article>;
        }
        const company = item.company;
        return <article key={key} className="discovery-row company-row" data-market-key={company.id}>
        <div className="discovery-row-main"><DiscoveryIdentity name={company.name} image={company.logo_url} href={safeExternalUrl(company.website)} company subtitle={`가입 광고주 · ${company.verification}`} /><p className="discovery-description">{companyReputationLabel(company.reputation)}</p></div>
        <div className="discovery-price">{company.open_campaign_count ? <button className="inline-action" onClick={() => update({ view: "campaign", company: String(company.id) })}>공개 캠페인 {company.open_campaign_count}건 →</button> : <span className="small-muted">새로운 협업을 제안해 보세요</span>}</div>
        <div className="discovery-actions"><button className="button primary" disabled={chatDisabled || (company.eligible === false && !company.contact_thread)} onClick={() => openDiscoveryChat({ channel_id: activeChannel, company_id: company.id }, company.contact_thread, onOpenThread, expanded)}>{company.contact_thread ? "대화 이어가기" : company.eligible === false ? "승인 확인 중" : "채팅하기"}</button></div>
      </article>;
      })}
      {!loading && !error && !rowsPresent ? <EmptyState title={view === "campaign" ? "조건에 맞는 캠페인이 없습니다" : "조건에 맞는 광고주가 없습니다"} actions={<button className="button quiet" onClick={reset}>검색 조건 초기화</button>} /> : null}
    </div>
    <DiscoveryPagination page={filters.page} total={total} loading={loading} onPage={goPage} />
  </section>;
}
