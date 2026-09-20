"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { channelTitle, number, timestamp, type Channel } from "@/lib/creator-api";
import { matchingApi, type MarketCampaign, type Offer } from "@/lib/matching-api";
import { CATEGORIES, CONTENT_FORMATS } from "@/lib/matching-options";
import { SHARED_DATA_OPTIONS, companyReputationLabel, validateApplicationInput } from "@/lib/safety";
import { CompanyDirectory } from "./company-directory";
import { Badge, Select, TabPanel, Tabs } from "./ui";
import { useUrlTab } from "./use-url-tab";

const CLOSED_APPLICATIONS = ["DECLINED", "WITHDRAWN", "EXPIRED"];
const PAGE_SIZE = 20;

const MARKET_ORDERINGS = [
  { value: "published", label: "최신 공개 순" },
  { value: "budget_desc", label: "예산 높은 순" },
  { value: "budget_asc", label: "예산 낮은 순" },
];

export function CreatorMarket({ channels, csrf, onChanged, onOpenThread, onConnectChannel }: { channels: Channel[]; csrf: string; onChanged: () => Promise<void>; onOpenThread: (id: string) => void; onConnectChannel: () => void }) {
  const sectionRef = useRef<HTMLElement>(null);
  const [view, setView] = useUrlTab("discover", ["campaigns", "companies"], "campaigns");
  const [keyword, setKeyword] = useState("");
  const [appliedKeyword, setAppliedKeyword] = useState("");
  const [category, setCategory] = useState("");
  const [format, setFormat] = useState("");
  const [budgetMin, setBudgetMin] = useState("");
  const [budgetMax, setBudgetMax] = useState("");
  const [appliedBudget, setAppliedBudget] = useState<[string, string]>(["", ""]);
  const [ordering, setOrdering] = useState("published");
  const [hideApplied, setHideApplied] = useState(false);
  const [offset, setOffset] = useState(0);
  const [mobileDetail, setMobileDetail] = useState(false);
  const [retry, setRetry] = useState(0);
  const [campaigns, setCampaigns] = useState<MarketCampaign[]>([]);
  const [total, setTotal] = useState(0);
  const [selected, setSelected] = useState(() => typeof window === "undefined" ? "" : new URLSearchParams(window.location.search).get("campaign") || "");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const [successOffer, setSuccessOffer] = useState("");
  const [channelId, setChannelId] = useState("");
  const [fee, setFee] = useState("");
  const [idea, setIdea] = useState("");
  const [schedule, setSchedule] = useState("");
  const [shared, setShared] = useState<string[]>([]);

  const reload = useCallback(async (signal?: AbortSignal) => {
    const params = new URLSearchParams({ limit: String(PAGE_SIZE), offset: String(offset), ordering });
    if (appliedKeyword.trim()) params.set("keyword", appliedKeyword.trim());
    if (category) params.set("category", category);
    if (format) params.set("format", format);
    if (appliedBudget[0]) params.set("budget_min", appliedBudget[0]);
    if (appliedBudget[1]) params.set("budget_max", appliedBudget[1]);
    if (hideApplied) params.set("hide_applied", "1");
    const data = await matchingApi<{ campaigns: MarketCampaign[]; total: number }>(`matching/campaigns/?${params}`, undefined, undefined, signal);
    if (signal?.aborted) return;
    setCampaigns(data.campaigns);
    setTotal(data.total);
    setSelected(previous => data.campaigns.some(campaign => campaign.id === previous) ? previous : data.campaigns[0]?.id || "");
  }, [appliedKeyword, category, format, appliedBudget, ordering, hideApplied, offset]);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true); setError(""); setCampaigns([]); setSuccess("");
    void reload(controller.signal)
      .catch(e => { if (!controller.signal.aborted) setError((e as Error).message); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [reload, retry]);

  useEffect(() => {
    setFee(""); setIdea(""); setSchedule(""); setShared([]);
  }, [selected]);

  useEffect(() => {
    if (window.matchMedia("(max-width: 700px)").matches) sectionRef.current?.scrollIntoView({ block: "start" });
  }, [mobileDetail]);

  // 채널 연결을 위해 탭을 옮겼다가 돌아와도 보던 공고를 유지한다.
  useEffect(() => {
    if (!selected) return;
    const url = new URL(window.location.href);
    if (url.searchParams.get("campaign") !== selected) {
      url.searchParams.set("campaign", selected);
      window.history.replaceState(null, "", url);
    }
  }, [selected]);

  useEffect(() => {
    if (!channels.some(channel => channel.id === channelId && channel.status === "CONNECTED")) {
      setChannelId(channels.find(channel => channel.status === "CONNECTED")?.id || "");
    }
  }, [channels, channelId]);

  const current = campaigns.find(campaign => campaign.id === selected) || null;
  const applied = current?.my_application && !CLOSED_APPLICATIONS.includes(current.my_application.status)
    && !(["APPLIED", "INTERESTED"].includes(current.my_application.status) && new Date(current.my_application.expires_at).getTime() <= Date.now());

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (!current || busy) return;
    const invalid = validateApplicationInput({ fee: Number(fee), idea, schedule, sharedFields: shared });
    if (invalid || !channelId) { setError(invalid || "지원할 채널을 선택해 주세요."); return; }
    setBusy(true); setError(""); setSuccess("");
    try {
      const result = await matchingApi<{ offer: Offer }>(`matching/campaigns/${current.id}/apply/`, csrf, {
        channel_id: channelId,
        creator_fee: Number(fee),
        idea: idea.trim(),
        available_schedule: schedule.trim(),
        shared_fields: shared,
      });
      setFee(""); setIdea(""); setSchedule(""); setShared([]);
      setSuccess("캠페인에 지원했습니다. 기업이 검토하면 채팅에서 이어서 협의합니다.");
      setSuccessOffer(result.offer.id);
      await reload();
      await onChanged();
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  function resetPage() {
    setOffset(0); setMobileDetail(false);
  }

  function focusCampaign(campaignId: string) {
    // 기업 상세에서 넘어올 때는 필터를 풀고 첫 페이지에서 해당 공고를 찾는다.
    setKeyword(""); setAppliedKeyword(""); setCategory(""); setFormat("");
    setBudgetMin(""); setBudgetMax(""); setAppliedBudget(["", ""]); setHideApplied(false); setOffset(0);
    setSelected(campaignId);
    const url = new URL(window.location.href);
    url.searchParams.set("campaign", campaignId);
    window.history.replaceState(null, "", url);
    setView("campaigns");
  }

  return <section ref={sectionRef} className={`creator-market${mobileDetail ? " market-detail-open" : ""}`} aria-label="탐색">
    <div className="page-header"><div><h2>탐색</h2></div></div>
    <div className="channel-navigation">
      <Tabs variant="pill" label="탐색 메뉴" value={view} onChange={setView} items={[{ key: "campaigns", label: "캠페인" }, { key: "companies", label: "기업" }]} />
    </div>
    <TabPanel label="탐색 메뉴" value={view}>
    {view === "companies" ? <CompanyDirectory channels={channels} csrf={csrf} onChanged={onChanged} onOpenThread={onOpenThread} onConnectChannel={onConnectChannel} onApplyCampaign={focusCampaign} /> : <>
    {error ? <div role="alert" className="notice">{error}</div> : null}
    {success ? <div role="status" className="success-notice notice-action"><span>{success}</span>{successOffer ? <button className="button primary" type="button" onClick={() => onOpenThread(`offer:${successOffer}`)}>채팅방 열기 →</button> : null}</div> : null}
    <form className="market-filters" onSubmit={event => { event.preventDefault(); setAppliedKeyword(keyword); setAppliedBudget([budgetMin, budgetMax]); resetPage(); }}>
      <label className="filter-keyword">캠페인 검색<input value={keyword} disabled={busy} maxLength={120} onChange={e => setKeyword(e.target.value)} placeholder="제목·브랜드" /></label>
      <Select id="market-category" label="업종" value={category} disabled={busy} onChange={value => { setCategory(value); resetPage(); }} options={[{ value: "", label: "전체" }, ...CATEGORIES.map(value => ({ value, label: value }))]} />
      <Select id="market-format" label="콘텐츠 형식" value={format} disabled={busy} onChange={value => { setFormat(value); resetPage(); }} options={[{ value: "", label: "전체" }, ...CONTENT_FORMATS.map(option => ({ value: option.value, label: option.label }))]} />
      <label className="filter-budget">최소 예산<input type="number" min="0" value={budgetMin} disabled={busy} onChange={e => setBudgetMin(e.target.value)} placeholder="원" /></label>
      <label className="filter-budget">최대 예산<input type="number" min="0" value={budgetMax} disabled={busy} onChange={e => setBudgetMax(e.target.value)} placeholder="원" /></label>
      <Select id="market-ordering" label="정렬" value={ordering} disabled={busy} onChange={value => { setOrdering(value); resetPage(); }} options={MARKET_ORDERINGS} />
      <label className="consent"><input type="checkbox" className="check" checked={hideApplied} disabled={busy} onChange={e => { setHideApplied(e.target.checked); resetPage(); }} /><span>지원 중인 캠페인 제외</span></label>
      <button className="button quiet" type="submit" disabled={busy}>검색</button>
    </form>
    {loading ? <p role="status">캠페인을 불러오고 있습니다…</p> : campaigns.length ? <div className="market-layout">
      <div className="market-list" role="group" aria-label="공개 캠페인 목록">
        <p className="small-muted">공개 캠페인 {number(total)}건</p>
        {campaigns.map(campaign => <button key={campaign.id} type="button" disabled={busy} aria-pressed={campaign.id === selected} className={campaign.id === selected ? "market-item selected" : "market-item"} onClick={() => { setSelected(campaign.id); setMobileDetail(true); setError(""); setSuccess(""); setSuccessOffer(""); }}>
          <strong>{campaign.title || campaign.brand}</strong>
          <small>{campaign.company_name} · {campaign.company_verification} · {companyReputationLabel(campaign.company_reputation)}</small>
          <span>{campaign.category} · {campaign.format} · {number(campaign.budget_min)}~{number(campaign.budget_max)}원</span>
          {campaign.my_application ? <em>지원 상태: {campaign.my_application.status_label}</em> : null}
        </button>)}
        <nav className="market-pagination" aria-label="캠페인 페이지">
          <button className="button quiet" disabled={busy || offset === 0} onClick={() => setOffset(previous => Math.max(0, previous - PAGE_SIZE))}>이전</button>
          <span>{Math.floor(offset / PAGE_SIZE) + 1} / {Math.max(1, Math.ceil(total / PAGE_SIZE))}</span>
          <button className="button quiet" disabled={busy || offset + PAGE_SIZE >= total} onClick={() => setOffset(previous => previous + PAGE_SIZE)}>다음</button>
        </nav>
      </div>
      {current ? <article className="matching-card market-detail">
        <button type="button" className="button quiet market-back" disabled={busy} onClick={() => setMobileDetail(false)}>← 캠페인 목록</button>
        <div className="card-heading"><div><p className="eyebrow">{current.company_name} · {current.company_verification} · {companyReputationLabel(current.company_reputation)}</p><h3>{current.title || current.brand}</h3></div><Badge tone="info">{current.format}</Badge></div>
        <dl className="detail-list">{[["캠페인 목표", current.objective], ["목표 시청자", current.audience], ["기업 총예산", `${number(current.budget_min)}~${number(current.budget_max)}원`], ["희망 일정", current.schedule], ["산출물·필수 메시지", current.deliverables], ["활용 권리", current.rights], ["수정 횟수", `${current.revisions}회`]].map(([label, value]) => <div key={label}><dt>{label}</dt><dd className="preserve-text">{value}</dd></div>)}</dl>
        {current.product_url ? <a href={current.product_url} target="_blank" rel="noreferrer">제품 보기 ↗</a> : null}
        <p className="small-muted">공개 {current.published_at ? timestamp(current.published_at) : ""}</p>
        {applied ? <div role="status" className="setup-notice notice-action"><span>지원 상태: {current.my_application!.status_label} · 채팅에서 기업과 이어서 협의하세요.</span><button className="button primary" type="button" onClick={() => onOpenThread(`offer:${current.my_application!.offer_id}`)}>채팅에서 이어하기</button></div> : !channelId ? <p className="setup-notice">지원하려면 <button type="button" className="inline-action" onClick={onConnectChannel}>채널 탭에서 YouTube 채널을 연결</button>하고 조건을 저장해 주세요.</p> : <form className="matching-form" onSubmit={submit}>
          <h4>{current.my_application ? "다시 지원하기" : "이 캠페인에 지원하기"}</h4>
          <Select id="apply-channel" label="지원 채널" value={channelId} disabled={busy} onChange={setChannelId} options={channels.filter(channel => channel.status === "CONNECTED").map(channel => ({ value: channel.id, label: channelTitle(channel) }))} />
          <label>희망 보수(원)<input type="number" min="1" required value={fee} onChange={e => setFee(e.target.value)} /></label>
          <label>콘텐츠 아이디어·조건<textarea required maxLength={5000} value={idea} onChange={e => setIdea(e.target.value)} placeholder="콘셉트·구성·소구 포인트" /></label>
          <label>가능 일정<input required maxLength={300} value={schedule} onChange={e => setSchedule(e.target.value)} placeholder="예: 10월 중순 공개 가능" /></label>
          <fieldset className="consent-fields"><legend>추가로 공유할 인증 데이터 (선택)</legend>{SHARED_DATA_OPTIONS.map(option => <label className="consent" key={option.value}><input type="checkbox" className="check" checked={shared.includes(option.value)} onChange={e => setShared(previous => e.target.checked ? [...previous, option.value] : previous.filter(item => item !== option.value))} /><span>{option.label}</span></label>)}</fieldset>
          <p className="action-consent">지원하면 {current.company_name}에 채널 이름·주소와 지원 내용이 공유됩니다.</p>
          <div className="form-actions"><button className="button primary" type="submit" disabled={busy}>{busy ? "지원 중…" : "지원하기"}</button></div>
        </form>}
      </article> : null}
    </div> : error ? <button className="button quiet" onClick={() => setRetry(previous => previous + 1)}>다시 불러오기</button> : <div className="empty-report"><p>조건에 맞는 공개 캠페인이 없습니다.</p>{offset > 0 ? <button className="button quiet" onClick={() => setOffset(0)}>첫 페이지로</button> : <p>새 캠페인이 공개되면 이곳에 표시됩니다.</p>}</div>}
    </>}
    </TabPanel>
  </section>;
}
