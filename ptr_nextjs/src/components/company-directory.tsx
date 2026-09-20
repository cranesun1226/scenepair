"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { channelTitle, number, type Channel } from "@/lib/creator-api";
import { matchingApi, type DirectoryCompany, type Offer } from "@/lib/matching-api";
import { CATEGORIES, CONTENT_FORMATS } from "@/lib/matching-options";
import { SHARED_DATA_OPTIONS, companyReputationLabel, validatePitchInput } from "@/lib/safety";
import { Badge, Select } from "./ui";

const CLOSED_PITCHES = ["DECLINED", "WITHDRAWN", "EXPIRED"];
const EXPIRING_PITCHES = ["APPLIED", "SENT", "COUNTER", "INTERESTED"];
const PAGE_SIZE = 20;

const ORDERINGS = [
  { value: "recent_campaign", label: "최근 캠페인 순" },
  { value: "completed_desc", label: "완료 많은 순" },
  { value: "name", label: "이름 순" },
];

function budgetLabel(company: DirectoryCompany) {
  if (company.budget_min == null || company.budget_max == null) return "협의";
  return `${number(company.budget_min)}~${number(company.budget_max)}원`;
}

export function CompanyDirectory({ channels, csrf, onChanged, onOpenThread, onConnectChannel, onApplyCampaign }: { channels: Channel[]; csrf: string; onChanged: () => Promise<void>; onOpenThread: (id: string) => void; onConnectChannel: () => void; onApplyCampaign: (campaignId: string) => void }) {
  const sectionRef = useRef<HTMLElement>(null);
  const [keyword, setKeyword] = useState("");
  const [appliedKeyword, setAppliedKeyword] = useState("");
  const [category, setCategory] = useState("");
  const [format, setFormat] = useState("");
  const [openOnly, setOpenOnly] = useState(false);
  const [hidePitched, setHidePitched] = useState(false);
  const [ordering, setOrdering] = useState("recent_campaign");
  const [offset, setOffset] = useState(0);
  const [mobileDetail, setMobileDetail] = useState(false);
  const [retry, setRetry] = useState(0);
  const [companies, setCompanies] = useState<DirectoryCompany[]>([]);
  const [total, setTotal] = useState(0);
  const [selected, setSelected] = useState(0);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const [successOffer, setSuccessOffer] = useState("");
  const [channelId, setChannelId] = useState("");
  const [pitchCategory, setPitchCategory] = useState("");
  const [pitchFormat, setPitchFormat] = useState("");
  const [fee, setFee] = useState("");
  const [idea, setIdea] = useState("");
  const [schedule, setSchedule] = useState("");
  const [shared, setShared] = useState<string[]>([]);

  const reload = useCallback(async (signal?: AbortSignal) => {
    const params = new URLSearchParams({ limit: String(PAGE_SIZE), offset: String(offset), ordering });
    if (appliedKeyword.trim()) params.set("keyword", appliedKeyword.trim());
    if (category) params.set("category", category);
    if (format) params.set("format", format);
    if (openOnly) params.set("has_open_campaign", "1");
    if (hidePitched) params.set("hide_pitched", "1");
    const data = await matchingApi<{ companies: DirectoryCompany[]; total: number }>(`matching/companies/?${params}`, undefined, undefined, signal);
    if (signal?.aborted) return;
    setCompanies(data.companies);
    setTotal(data.total);
    setSelected(previous => data.companies.some(company => company.id === previous) ? previous : data.companies[0]?.id || 0);
  }, [appliedKeyword, category, format, openOnly, hidePitched, ordering, offset]);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true); setError(""); setCompanies([]); setSuccess("");
    void reload(controller.signal)
      .catch(e => { if (!controller.signal.aborted) setError((e as Error).message); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [reload, retry]);

  useEffect(() => {
    setPitchCategory(""); setPitchFormat(""); setFee(""); setIdea(""); setSchedule(""); setShared([]);
  }, [selected]);

  useEffect(() => {
    if (window.matchMedia("(max-width: 700px)").matches) sectionRef.current?.scrollIntoView({ block: "start" });
  }, [mobileDetail]);

  useEffect(() => {
    if (!channels.some(channel => channel.id === channelId && channel.status === "CONNECTED")) {
      setChannelId(channels.find(channel => channel.status === "CONNECTED")?.id || "");
    }
  }, [channels, channelId]);

  function resetPage() {
    setOffset(0); setMobileDetail(false);
  }

  const current = companies.find(company => company.id === selected) || null;
  const pitched = current?.my_pitch && !CLOSED_PITCHES.includes(current.my_pitch.status)
    && !(EXPIRING_PITCHES.includes(current.my_pitch.status) && new Date(current.my_pitch.expires_at).getTime() <= Date.now());

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (!current || busy) return;
    const invalid = validatePitchInput({ channelId, category: pitchCategory, format: pitchFormat, fee: Number(fee), idea, schedule, sharedFields: shared });
    if (invalid) { setError(invalid); return; }
    setBusy(true); setError(""); setSuccess("");
    try {
      const result = await matchingApi<{ offer: Offer }>(`matching/companies/${current.id}/pitch/`, csrf, {
        channel_id: channelId,
        category: pitchCategory,
        format: pitchFormat,
        creator_fee: Number(fee),
        idea: idea.trim(),
        available_schedule: schedule.trim(),
        shared_fields: shared,
        client_key: crypto.randomUUID(),
      });
      setPitchCategory(""); setPitchFormat(""); setFee(""); setIdea(""); setSchedule(""); setShared([]);
      setSuccess("기업에 역제안을 보냈습니다. 수락 전에도 채팅에서 조건을 협의할 수 있습니다.");
      setSuccessOffer(result.offer.id);
      await reload();
      await onChanged();
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  return <section ref={sectionRef} className={`creator-market${mobileDetail ? " market-detail-open" : ""}`} aria-label="기업 탐색">
    {error ? <div role="alert" className="notice">{error}</div> : null}
    {success ? <div role="status" className="success-notice notice-action"><span>{success}</span>{successOffer ? <button className="button primary" type="button" onClick={() => onOpenThread(`offer:${successOffer}`)}>채팅방 열기 →</button> : null}</div> : null}
    <form className="market-filters" onSubmit={event => { event.preventDefault(); setAppliedKeyword(keyword); resetPage(); }}>
      <label className="filter-keyword">기업 검색<input value={keyword} disabled={busy} maxLength={120} onChange={e => setKeyword(e.target.value)} placeholder="기업명" /></label>
      <Select id="company-category" label="업종" value={category} disabled={busy} onChange={value => { setCategory(value); resetPage(); }} options={[{ value: "", label: "전체" }, ...CATEGORIES.map(value => ({ value, label: value }))]} />
      <Select id="company-format" label="콘텐츠 형식" value={format} disabled={busy} onChange={value => { setFormat(value); resetPage(); }} options={[{ value: "", label: "전체" }, ...CONTENT_FORMATS.map(option => ({ value: option.value, label: option.label }))]} />
      <Select id="company-ordering" label="정렬" value={ordering} disabled={busy} onChange={value => { setOrdering(value); resetPage(); }} options={ORDERINGS} />
      <label className="consent"><input type="checkbox" className="check" checked={openOnly} disabled={busy} onChange={e => { setOpenOnly(e.target.checked); resetPage(); }} /><span>공개 캠페인 보유</span></label>
      <label className="consent"><input type="checkbox" className="check" checked={hidePitched} disabled={busy} onChange={e => { setHidePitched(e.target.checked); resetPage(); }} /><span>역제안 중인 기업 제외</span></label>
      <button className="button quiet" type="submit" disabled={busy}>검색</button>
    </form>
    {loading ? <p role="status">기업을 불러오고 있습니다…</p> : companies.length ? <div className="market-layout">
      <div className="market-list" role="group" aria-label="등록 기업 목록">
        <p className="small-muted">등록 기업 {number(total)}곳</p>
        {companies.map(company => <button key={company.id} type="button" disabled={busy} aria-pressed={company.id === selected} className={company.id === selected ? "market-item selected" : "market-item"} onClick={() => { setSelected(company.id); setMobileDetail(true); setError(""); setSuccess(""); setSuccessOffer(""); }}>
          <strong>{company.name}</strong>
          <small>{company.verification} · {companyReputationLabel(company.reputation)}</small>
          <span>{company.categories.join(", ") || "업종 협의"} · {company.formats.join(", ") || "형식 협의"}</span>
          <span>예산 {budgetLabel(company)} · 공개 {company.open_campaigns.length}건</span>
          {company.my_pitch ? <em>역제안 상태: {company.my_pitch.status_label}</em> : null}
        </button>)}
        <nav className="market-pagination" aria-label="기업 페이지">
          <button className="button quiet" disabled={busy || offset === 0} onClick={() => setOffset(previous => Math.max(0, previous - PAGE_SIZE))}>이전</button>
          <span>{Math.floor(offset / PAGE_SIZE) + 1} / {Math.max(1, Math.ceil(total / PAGE_SIZE))}</span>
          <button className="button quiet" disabled={busy || offset + PAGE_SIZE >= total} onClick={() => setOffset(previous => previous + PAGE_SIZE)}>다음</button>
        </nav>
      </div>
      {current ? <article className="matching-card market-detail">
        <button type="button" className="button quiet market-back" disabled={busy} onClick={() => setMobileDetail(false)}>← 기업 목록</button>
        <div className="card-heading"><div><p className="eyebrow">{current.verification} · {companyReputationLabel(current.reputation)}</p><h3>{current.name}</h3></div><Badge tone="info">{current.formats[0] || "형식 협의"}</Badge></div>
        <dl className="detail-list">{[["협업 업종", current.categories.join(", ") || "협의"], ["콘텐츠 형식", current.formats.join(", ") || "협의"], ["예산 범위", budgetLabel(current)]].map(([label, value]) => <div key={label}><dt>{label}</dt><dd className="preserve-text">{value}</dd></div>)}</dl>
        {current.website ? <a href={current.website} target="_blank" rel="noreferrer">기업 사이트 보기 ↗</a> : null}
        {current.open_campaigns.length ? <div className="request-applicants"><h4>공개 캠페인 {current.open_campaigns.length}건</h4>
          <ul className="action-list">{current.open_campaigns.map(campaign => <li key={campaign.id}><button type="button" className="action-item" onClick={() => onApplyCampaign(campaign.id)}>
            <span className="action-item-copy"><strong>{campaign.title}</strong><small>{campaign.category} · {campaign.format} · {number(campaign.budget_min)}~{number(campaign.budget_max)}원</small></span>
            <span className="action-item-go">지원하기 →</span>
          </button></li>)}</ul>
        </div> : <p className="small-muted">현재 공개 캠페인이 없습니다. 역제안으로 먼저 협업을 제안할 수 있습니다.</p>}
        {pitched ? <div role="status" className="setup-notice notice-action"><span>역제안 상태: {current.my_pitch!.status_label} · 채팅에서 기업과 이어서 협의하세요.</span><button className="button primary" type="button" onClick={() => onOpenThread(`offer:${current.my_pitch!.offer_id}`)}>채팅에서 이어하기</button></div> : !channelId ? <p className="setup-notice">역제안하려면 <button type="button" className="inline-action" onClick={onConnectChannel}>채널 탭에서 YouTube 채널을 연결</button>하고 조건을 저장해 주세요.</p> : <form className="matching-form" onSubmit={submit}>
          <h4>{current.my_pitch ? "다시 역제안하기" : "이 기업에 역제안하기"}</h4>
          <Select id="pitch-channel" label="역제안 채널" value={channelId} disabled={busy} onChange={setChannelId} options={channels.filter(channel => channel.status === "CONNECTED").map(channel => ({ value: channel.id, label: channelTitle(channel) }))} />
          <Select id="pitch-category" label="업종" value={pitchCategory} disabled={busy} onChange={setPitchCategory} options={[{ value: "", label: "선택" }, ...CATEGORIES.map(value => ({ value, label: value }))]} />
          <Select id="pitch-format" label="콘텐츠 형식" value={pitchFormat} disabled={busy} onChange={setPitchFormat} options={[{ value: "", label: "선택" }, ...CONTENT_FORMATS.map(option => ({ value: option.value, label: option.label }))]} />
          <label>희망 보수(원)<input type="number" min="1" required value={fee} onChange={e => setFee(e.target.value)} /></label>
          <label>PPL 아이디어·조건<textarea required maxLength={5000} value={idea} onChange={e => setIdea(e.target.value)} placeholder="콘셉트·구성·소구 포인트" /></label>
          <label>가능 일정<input required maxLength={300} value={schedule} onChange={e => setSchedule(e.target.value)} placeholder="예: 10월 중순 공개 가능" /></label>
          <fieldset className="consent-fields"><legend>추가로 공유할 인증 데이터 (선택)</legend>{SHARED_DATA_OPTIONS.map(option => <label className="consent" key={option.value}><input type="checkbox" className="check" checked={shared.includes(option.value)} onChange={e => setShared(previous => e.target.checked ? [...previous, option.value] : previous.filter(item => item !== option.value))} /><span>{option.label}</span></label>)}</fieldset>
          <p className="action-consent">역제안하면 {current.name}에 채널 이름·주소와 제안 내용이 공유되고 채팅방이 열립니다.</p>
          <div className="form-actions"><button className="button primary" type="submit" disabled={busy}>{busy ? "역제안 중…" : "역제안하기"}</button></div>
        </form>}
      </article> : null}
    </div> : error ? <button className="button quiet" onClick={() => setRetry(previous => previous + 1)}>다시 불러오기</button> : <div className="empty-report"><p>조건에 맞는 기업이 없습니다.</p>{offset > 0 ? <button className="button quiet" onClick={() => setOffset(0)}>첫 페이지로</button> : <p>새 기업이 승인되면 이곳에 표시됩니다.</p>}</div>}
  </section>;
}
