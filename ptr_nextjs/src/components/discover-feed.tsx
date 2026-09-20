"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { channelTitle, number, timestamp, type Channel } from "@/lib/creator-api";
import { matchingApi, type DirectoryCompany, type DiscoverItem, type MarketCampaign, type Offer } from "@/lib/matching-api";
import { CATEGORIES, CONTENT_FORMATS } from "@/lib/matching-options";
import { SHARED_DATA_OPTIONS, companyReputationLabel, validateApplicationInput, validatePitchInput } from "@/lib/safety";
import { Badge, Select } from "./ui";

const CLOSED = ["DECLINED", "WITHDRAWN", "EXPIRED"];
const EXPIRING = ["APPLIED", "SENT", "COUNTER", "INTERESTED"];
const PAGE_SIZE = 20;

const BUDGETS = [
  { value: "", label: "전체", min: "", max: "" },
  { value: "u100", label: "100만원 이하", min: "", max: "1000000" },
  { value: "m100_500", label: "100~500만원", min: "1000000", max: "5000000" },
  { value: "o500", label: "500만원 이상", min: "5000000", max: "" },
];

const ORDERINGS = [
  { value: "recent", label: "최신순" },
  { value: "budget_desc", label: "예산 높은 순" },
];

function itemKey(item: DiscoverItem) {
  return item.kind === "campaign" ? `campaign:${item.campaign.id}` : `company:${item.company.id}`;
}

function isOpen(ref: { status: string; expires_at: string } | null) {
  return !!ref && !CLOSED.includes(ref.status)
    && !(EXPIRING.includes(ref.status) && new Date(ref.expires_at).getTime() <= Date.now());
}

function companyBudget(company: DirectoryCompany) {
  if (company.budget_min == null || company.budget_max == null) return "협의";
  return `${number(company.budget_min)}~${number(company.budget_max)}원`;
}

export function DiscoverFeed({ channels, csrf, onChanged, onOpenThread, onConnectChannel }: { channels: Channel[]; csrf: string; onChanged: () => Promise<void>; onOpenThread: (id: string) => void; onConnectChannel: () => void }) {
  const sectionRef = useRef<HTMLElement>(null);
  const [keyword, setKeyword] = useState("");
  const [appliedKeyword, setAppliedKeyword] = useState("");
  const [category, setCategory] = useState("");
  const [format, setFormat] = useState("");
  const [budget, setBudget] = useState("");
  const [ordering, setOrdering] = useState("recent");
  const [hideContacted, setHideContacted] = useState(false);
  const [offset, setOffset] = useState(0);
  const [mobileDetail, setMobileDetail] = useState(false);
  const [retry, setRetry] = useState(0);
  const [items, setItems] = useState<DiscoverItem[]>([]);
  const [total, setTotal] = useState(0);
  const [selected, setSelected] = useState(() => typeof window === "undefined" ? "" : new URLSearchParams(window.location.search).get("opportunity") || "");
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
  const [pitchCategory, setPitchCategory] = useState("");
  const [pitchFormat, setPitchFormat] = useState("");

  const reload = useCallback(async (signal?: AbortSignal) => {
    const preset = BUDGETS.find(option => option.value === budget);
    const params = new URLSearchParams({ limit: String(PAGE_SIZE), offset: String(offset), ordering });
    if (appliedKeyword.trim()) params.set("keyword", appliedKeyword.trim());
    if (category) params.set("category", category);
    if (format) params.set("format", format);
    if (preset?.min) params.set("budget_min", preset.min);
    if (preset?.max) params.set("budget_max", preset.max);
    if (hideContacted) params.set("hide_contacted", "1");
    const data = await matchingApi<{ items: DiscoverItem[]; total: number }>(`matching/discover/?${params}`, undefined, undefined, signal);
    if (signal?.aborted) return;
    setItems(data.items);
    setTotal(data.total);
    setSelected(previous => data.items.some(item => itemKey(item) === previous) ? previous : data.items[0] ? itemKey(data.items[0]) : "");
  }, [appliedKeyword, category, format, budget, ordering, hideContacted, offset]);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true); setError(""); setItems([]); setSuccess("");
    void reload(controller.signal)
      .catch(e => { if (!controller.signal.aborted) setError((e as Error).message); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [reload, retry]);

  useEffect(() => {
    setFee(""); setIdea(""); setSchedule(""); setShared([]); setPitchCategory(""); setPitchFormat("");
  }, [selected]);

  useEffect(() => {
    if (window.matchMedia("(max-width: 700px)").matches) sectionRef.current?.scrollIntoView({ block: "start" });
  }, [mobileDetail]);

  useEffect(() => {
    if (!selected) return;
    const url = new URL(window.location.href);
    if (url.searchParams.get("opportunity") !== selected) {
      url.searchParams.set("opportunity", selected);
      window.history.replaceState(null, "", url);
    }
  }, [selected]);

  useEffect(() => {
    if (!channels.some(channel => channel.id === channelId && channel.status === "CONNECTED")) {
      setChannelId(channels.find(channel => channel.status === "CONNECTED")?.id || "");
    }
  }, [channels, channelId]);

  function resetPage() {
    setOffset(0); setMobileDetail(false);
  }

  function pick(item: DiscoverItem) {
    setSelected(itemKey(item)); setMobileDetail(true); setError(""); setSuccess(""); setSuccessOffer("");
  }

  const current = items.find(item => itemKey(item) === selected) || null;
  const campaign: MarketCampaign | null = current?.kind === "campaign" ? current.campaign : null;
  const company: DirectoryCompany | null = current?.kind === "company" ? current.company : null;
  const applied = isOpen(campaign?.my_application || null);
  const pitched = isOpen(company?.my_pitch || null);

  async function submitApply(event: React.FormEvent) {
    event.preventDefault();
    if (!campaign || busy) return;
    const invalid = validateApplicationInput({ fee: Number(fee), idea, schedule, sharedFields: shared });
    if (invalid || !channelId) { setError(invalid || "지원할 채널을 선택해 주세요."); return; }
    setBusy(true); setError(""); setSuccess("");
    try {
      const result = await matchingApi<{ offer: Offer }>(`matching/campaigns/${campaign.id}/apply/`, csrf, {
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

  async function submitPitch(event: React.FormEvent) {
    event.preventDefault();
    if (!company || busy) return;
    const invalid = validatePitchInput({ channelId, category: pitchCategory, format: pitchFormat, fee: Number(fee), idea, schedule, sharedFields: shared });
    if (invalid) { setError(invalid); return; }
    setBusy(true); setError(""); setSuccess("");
    try {
      const result = await matchingApi<{ offer: Offer }>(`matching/companies/${company.id}/pitch/`, csrf, {
        channel_id: channelId,
        category: pitchCategory,
        format: pitchFormat,
        creator_fee: Number(fee),
        idea: idea.trim(),
        available_schedule: schedule.trim(),
        shared_fields: shared,
        client_key: crypto.randomUUID(),
      });
      setFee(""); setIdea(""); setSchedule(""); setShared([]); setPitchCategory(""); setPitchFormat("");
      setSuccess("기업에 역제안을 보냈습니다. 수락 전에도 채팅에서 조건을 협의할 수 있습니다.");
      setSuccessOffer(result.offer.id);
      await reload();
      await onChanged();
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  return <section ref={sectionRef} className={`creator-market${mobileDetail ? " market-detail-open" : ""}`} aria-label="탐색">
    <div className="page-header"><div><h2>탐색</h2></div></div>
    {error ? <div role="alert" className="notice">{error}</div> : null}
    {success ? <div role="status" className="success-notice notice-action"><span>{success}</span>{successOffer ? <button className="button primary" type="button" onClick={() => onOpenThread(`offer:${successOffer}`)}>채팅방 열기 →</button> : null}</div> : null}
    <form className="market-filters" role="search" aria-label="검색 조건" onSubmit={event => { event.preventDefault(); setAppliedKeyword(keyword); resetPage(); }}>
      <label className="filter-keyword">검색<input value={keyword} disabled={busy} maxLength={120} onChange={e => setKeyword(e.target.value)} placeholder="제목·브랜드·기업명" /></label>
      <Select id="discover-category" label="업종" value={category} disabled={busy} onChange={value => { setCategory(value); resetPage(); }} options={[{ value: "", label: "전체" }, ...CATEGORIES.map(value => ({ value, label: value }))]} />
      <Select id="discover-format" label="형식" value={format} disabled={busy} onChange={value => { setFormat(value); resetPage(); }} options={[{ value: "", label: "전체" }, ...CONTENT_FORMATS.map(option => ({ value: option.value, label: option.label }))]} />
      <Select id="discover-budget" label="예산" value={budget} disabled={busy} onChange={value => { setBudget(value); resetPage(); }} options={BUDGETS} />
      <Select id="discover-ordering" label="정렬" value={ordering} disabled={busy} onChange={value => { setOrdering(value); resetPage(); }} options={ORDERINGS} />
      <label className="consent"><input type="checkbox" className="check" checked={hideContacted} disabled={busy} onChange={e => { setHideContacted(e.target.checked); resetPage(); }} /><span>진행 중 제외</span></label>
      <button className="button quiet" type="submit" disabled={busy}>검색</button>
    </form>
    {loading ? <p role="status">협업 기회를 불러오고 있습니다…</p> : items.length ? <div className="market-layout">
      <div className="market-list" role="group" aria-label="협업 기회 목록">
        <p className="small-muted">협업 기회 {number(total)}건</p>
        {items.map(item => item.kind === "campaign" ? <button key={itemKey(item)} type="button" disabled={busy} aria-pressed={itemKey(item) === selected} className={itemKey(item) === selected ? "market-item selected" : "market-item"} onClick={() => pick(item)}>
          <strong><Badge tone="info">캠페인</Badge> {item.campaign.title || item.campaign.brand}</strong>
          <small>{item.campaign.company_name} · {companyReputationLabel(item.campaign.company_reputation)}</small>
          <span>{item.campaign.category} · {item.campaign.format} · {number(item.campaign.budget_min)}~{number(item.campaign.budget_max)}원</span>
          {item.campaign.my_application ? <em>지원 상태: {item.campaign.my_application.status_label}</em> : null}
        </button> : <button key={itemKey(item)} type="button" disabled={busy} aria-pressed={itemKey(item) === selected} className={itemKey(item) === selected ? "market-item selected" : "market-item"} onClick={() => pick(item)}>
          <strong><Badge tone="success">기업</Badge> {item.company.name}</strong>
          <small>{item.company.verification} · {companyReputationLabel(item.company.reputation)}</small>
          <span>{item.company.categories.join(", ") || "업종 협의"} · 예산 {companyBudget(item.company)} · 공개 {item.company.open_campaigns.length}건</span>
          {item.company.my_pitch ? <em>역제안 상태: {item.company.my_pitch.status_label}</em> : null}
        </button>)}
        <nav className="market-pagination" aria-label="탐색 페이지">
          <button className="button quiet" disabled={busy || offset === 0} onClick={() => setOffset(previous => Math.max(0, previous - PAGE_SIZE))}>이전</button>
          <span>{Math.floor(offset / PAGE_SIZE) + 1} / {Math.max(1, Math.ceil(total / PAGE_SIZE))}</span>
          <button className="button quiet" disabled={busy || offset + PAGE_SIZE >= total} onClick={() => setOffset(previous => previous + PAGE_SIZE)}>다음</button>
        </nav>
      </div>
      {campaign ? <article className="matching-card market-detail">
        <button type="button" className="button quiet market-back" disabled={busy} onClick={() => setMobileDetail(false)}>← 목록으로</button>
        <div className="card-heading"><div><p className="eyebrow">{campaign.company_name} · {campaign.company_verification} · {companyReputationLabel(campaign.company_reputation)}</p><h3>{campaign.title || campaign.brand}</h3></div><Badge tone="info">{campaign.format}</Badge></div>
        <dl className="detail-list">{[["캠페인 목표", campaign.objective], ["목표 시청자", campaign.audience], ["기업 총예산", `${number(campaign.budget_min)}~${number(campaign.budget_max)}원`], ["희망 일정", campaign.schedule], ["산출물·필수 메시지", campaign.deliverables], ["활용 권리", campaign.rights], ["수정 횟수", `${campaign.revisions}회`]].map(([label, value]) => <div key={label}><dt>{label}</dt><dd className="preserve-text">{value}</dd></div>)}</dl>
        {campaign.product_url ? <a href={campaign.product_url} target="_blank" rel="noreferrer">제품 보기 ↗</a> : null}
        <p className="small-muted">공개 {campaign.published_at ? timestamp(campaign.published_at) : ""}</p>
        {applied ? <div role="status" className="setup-notice notice-action"><span>지원 상태: {campaign.my_application!.status_label} · 채팅에서 기업과 이어서 협의하세요.</span><button className="button primary" type="button" onClick={() => onOpenThread(`offer:${campaign.my_application!.offer_id}`)}>채팅에서 이어하기</button></div> : !channelId ? <p className="setup-notice">지원하려면 <button type="button" className="inline-action" onClick={onConnectChannel}>채널 탭에서 YouTube 채널을 연결</button>하고 조건을 저장해 주세요.</p> : <form className="matching-form" onSubmit={submitApply}>
          <h4>{campaign.my_application ? "다시 지원하기" : "이 캠페인에 지원하기"}</h4>
          <Select id="discover-apply-channel" label="지원 채널" value={channelId} disabled={busy} onChange={setChannelId} options={channels.filter(channel => channel.status === "CONNECTED").map(channel => ({ value: channel.id, label: channelTitle(channel) }))} />
          <label>희망 보수(원)<input type="number" min="1" required value={fee} onChange={e => setFee(e.target.value)} /></label>
          <label>콘텐츠 아이디어·조건<textarea required maxLength={5000} value={idea} onChange={e => setIdea(e.target.value)} placeholder="콘셉트·구성·소구 포인트" /></label>
          <label>가능 일정<input required maxLength={300} value={schedule} onChange={e => setSchedule(e.target.value)} placeholder="예: 10월 중순 공개 가능" /></label>
          <fieldset className="consent-fields"><legend>추가로 공유할 인증 데이터 (선택)</legend>{SHARED_DATA_OPTIONS.map(option => <label className="consent" key={option.value}><input type="checkbox" className="check" checked={shared.includes(option.value)} onChange={e => setShared(previous => e.target.checked ? [...previous, option.value] : previous.filter(item => item !== option.value))} /><span>{option.label}</span></label>)}</fieldset>
          <p className="action-consent">지원하면 {campaign.company_name}에 채널 이름·주소와 지원 내용이 공유됩니다.</p>
          <div className="form-actions"><button className="button primary" type="submit" disabled={busy}>{busy ? "지원 중…" : "지원하기"}</button></div>
        </form>}
      </article> : company ? <article className="matching-card market-detail">
        <button type="button" className="button quiet market-back" disabled={busy} onClick={() => setMobileDetail(false)}>← 목록으로</button>
        <div className="card-heading"><div><p className="eyebrow">{company.verification} · {companyReputationLabel(company.reputation)}</p><h3>{company.name}</h3></div><Badge tone="success">기업</Badge></div>
        <dl className="detail-list">{[["협업 업종", company.categories.join(", ") || "협의"], ["콘텐츠 형식", company.formats.join(", ") || "협의"], ["예산 범위", companyBudget(company)]].map(([label, value]) => <div key={label}><dt>{label}</dt><dd className="preserve-text">{value}</dd></div>)}</dl>
        {company.website ? <a href={company.website} target="_blank" rel="noreferrer">기업 사이트 보기 ↗</a> : null}
        {company.open_campaigns.length ? <div className="request-applicants"><h4>공개 캠페인 {company.open_campaigns.length}건</h4>
          <ul className="action-list">{company.open_campaigns.map(entry => <li key={entry.id}><div className="action-item"><span className="action-item-copy"><strong>{entry.title}</strong><small>{entry.category} · {entry.format} · {number(entry.budget_min)}~{number(entry.budget_max)}원</small></span></div></li>)}</ul>
        </div> : <p className="small-muted">현재 공개 캠페인이 없습니다. 역제안으로 먼저 협업을 제안할 수 있습니다.</p>}
        {pitched ? <div role="status" className="setup-notice notice-action"><span>역제안 상태: {company.my_pitch!.status_label} · 채팅에서 기업과 이어서 협의하세요.</span><button className="button primary" type="button" onClick={() => onOpenThread(`offer:${company.my_pitch!.offer_id}`)}>채팅에서 이어하기</button></div> : !channelId ? <p className="setup-notice">역제안하려면 <button type="button" className="inline-action" onClick={onConnectChannel}>채널 탭에서 YouTube 채널을 연결</button>하고 조건을 저장해 주세요.</p> : <form className="matching-form" onSubmit={submitPitch}>
          <h4>{company.my_pitch ? "다시 역제안하기" : "이 기업에 역제안하기"}</h4>
          <Select id="discover-pitch-channel" label="역제안 채널" value={channelId} disabled={busy} onChange={setChannelId} options={channels.filter(channel => channel.status === "CONNECTED").map(channel => ({ value: channel.id, label: channelTitle(channel) }))} />
          <Select id="discover-pitch-category" label="업종" value={pitchCategory} disabled={busy} onChange={setPitchCategory} options={[{ value: "", label: "선택" }, ...CATEGORIES.map(value => ({ value, label: value }))]} />
          <Select id="discover-pitch-format" label="콘텐츠 형식" value={pitchFormat} disabled={busy} onChange={setPitchFormat} options={[{ value: "", label: "선택" }, ...CONTENT_FORMATS.map(option => ({ value: option.value, label: option.label }))]} />
          <label>희망 보수(원)<input type="number" min="1" required value={fee} onChange={e => setFee(e.target.value)} /></label>
          <label>PPL 아이디어·조건<textarea required maxLength={5000} value={idea} onChange={e => setIdea(e.target.value)} placeholder="콘셉트·구성·소구 포인트" /></label>
          <label>가능 일정<input required maxLength={300} value={schedule} onChange={e => setSchedule(e.target.value)} placeholder="예: 10월 중순 공개 가능" /></label>
          <fieldset className="consent-fields"><legend>추가로 공유할 인증 데이터 (선택)</legend>{SHARED_DATA_OPTIONS.map(option => <label className="consent" key={option.value}><input type="checkbox" className="check" checked={shared.includes(option.value)} onChange={e => setShared(previous => e.target.checked ? [...previous, option.value] : previous.filter(item => item !== option.value))} /><span>{option.label}</span></label>)}</fieldset>
          <p className="action-consent">역제안하면 {company.name}에 채널 이름·주소와 제안 내용이 공유되고 채팅방이 열립니다.</p>
          <div className="form-actions"><button className="button primary" type="submit" disabled={busy}>{busy ? "역제안 중…" : "역제안하기"}</button></div>
        </form>}
      </article> : null}
    </div> : error ? <button className="button quiet" onClick={() => setRetry(previous => previous + 1)}>다시 불러오기</button> : <div className="empty-report"><p>조건에 맞는 협업 기회가 없습니다.</p>{offset > 0 ? <button className="button quiet" onClick={() => setOffset(0)}>첫 페이지로</button> : <p>새 캠페인과 기업이 등록되면 이곳에 표시됩니다.</p>}</div>}
  </section>;
}
