"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { number } from "@/lib/creator-api";
import { countryLabel } from "@/lib/creator-labels";
import { matchingApi, type BusinessCreator, type Campaign, type Offer } from "@/lib/matching-api";
import { CATEGORIES, CONTENT_FORMATS } from "@/lib/matching-options";
import { creatorReputationLabel, validateProposalInput } from "@/lib/safety";
import { Badge, Select } from "./ui";

const CLOSED_PROPOSALS = ["DECLINED", "WITHDRAWN", "EXPIRED"];
const EXPIRING_PROPOSALS = ["SENT", "INTERESTED"];
const ACTIVE_CAMPAIGNS = ["RECEIVED", "NEEDS_INFO", "SOURCING", "PROPOSED", "NEGOTIATING"];
const PAGE_SIZE = 20;

const DISCOVERY_ORDERINGS = [
  { value: "updated", label: "최신 조건 순" },
  { value: "fee_asc", label: "보수 낮은 순" },
  { value: "fee_desc", label: "보수 높은 순" },
  { value: "subscribers_desc", label: "구독자 많은 순" },
];

const AVAILABILITIES = ["상시 가능", "제안별 협의", "기간 지정"];

export function CreatorDiscovery({ campaigns, csrf, onChanged, onOpenThread, onNew, highlightCampaignId = "" }: { campaigns: Campaign[]; csrf: string; onChanged: () => Promise<void>; onOpenThread: (id: string) => void; onNew: () => void; highlightCampaignId?: string }) {
  const sectionRef = useRef<HTMLElement>(null);
  const [keyword, setKeyword] = useState("");
  const [appliedKeyword, setAppliedKeyword] = useState("");
  const [category, setCategory] = useState("");
  const [format, setFormat] = useState("");
  const [feeMin, setFeeMin] = useState("");
  const [feeMax, setFeeMax] = useState("");
  const [appliedFee, setAppliedFee] = useState<[string, string]>(["", ""]);
  const [minSubs, setMinSubs] = useState("");
  const [appliedSubs, setAppliedSubs] = useState("");
  const [availability, setAvailability] = useState("");
  const [ordering, setOrdering] = useState("updated");
  const [hideContacted, setHideContacted] = useState(false);
  const [campaignId, setCampaignId] = useState("");
  const [offset, setOffset] = useState(0);
  const [mobileDetail, setMobileDetail] = useState(false);
  const [retry, setRetry] = useState(0);
  const [creators, setCreators] = useState<BusinessCreator[]>([]);
  const [total, setTotal] = useState(0);
  const [selected, setSelected] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const [successOffer, setSuccessOffer] = useState("");
  const [fee, setFee] = useState("");
  const [note, setNote] = useState("");

  const proposable = useMemo(() => campaigns.filter(campaign => campaign.mode === "DIRECT" && ACTIVE_CAMPAIGNS.includes(campaign.status)), [campaigns]);

  const reload = useCallback(async (signal?: AbortSignal) => {
    const params = new URLSearchParams({ limit: String(PAGE_SIZE), offset: String(offset), ordering });
    if (appliedKeyword.trim()) params.set("keyword", appliedKeyword.trim());
    if (category) params.set("category", category);
    if (format) params.set("format", format);
    if (appliedFee[0]) params.set("fee_min", appliedFee[0]);
    if (appliedFee[1]) params.set("fee_max", appliedFee[1]);
    if (appliedSubs) params.set("min_subscribers", appliedSubs);
    if (availability) params.set("availability", availability);
    if (hideContacted) params.set("hide_contacted", "1");
    if (campaignId) params.set("campaign_id", campaignId);
    const data = await matchingApi<{ creators: BusinessCreator[]; total: number }>(`business/creators/?${params}`, undefined, undefined, signal);
    if (signal?.aborted) return;
    setCreators(data.creators);
    setTotal(data.total);
    setSelected(previous => data.creators.some(creator => creator.channel_id === previous) ? previous : data.creators[0]?.channel_id || "");
  }, [appliedKeyword, category, format, appliedFee, appliedSubs, availability, ordering, hideContacted, campaignId, offset]);

  function resetPage() {
    setOffset(0); setMobileDetail(false);
  }

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true); setError(""); setCreators([]); setSuccess("");
    void reload(controller.signal)
      .catch(e => { if (!controller.signal.aborted) setError((e as Error).message); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [reload, retry]);

  useEffect(() => {
    setFee(""); setNote("");
  }, [selected, campaignId]);

  useEffect(() => {
    if (window.matchMedia("(max-width: 700px)").matches) sectionRef.current?.scrollIntoView({ block: "start" });
  }, [mobileDetail]);

  useEffect(() => {
    if (!proposable.some(campaign => campaign.id === campaignId)) {
      setCampaignId(proposable[0]?.id || "");
    }
  }, [campaigns, campaignId, proposable]);

  // 의뢰 작성 후 복귀하면 방금 만든 캠페인을 제안 대상으로 자동 선택한다. 한 번만 적용한다.
  const consumedHighlight = useRef("");
  useEffect(() => {
    if (!highlightCampaignId || highlightCampaignId === consumedHighlight.current) return;
    if (proposable.some(campaign => campaign.id === highlightCampaignId)) {
      consumedHighlight.current = highlightCampaignId;
      setCampaignId(highlightCampaignId);
    }
  }, [highlightCampaignId, proposable]);

  const current = creators.find(creator => creator.channel_id === selected) || null;
  const proposed = current?.my_proposal && !CLOSED_PROPOSALS.includes(current.my_proposal.status)
    && !(EXPIRING_PROPOSALS.includes(current.my_proposal.status) && new Date(current.my_proposal.expires_at).getTime() <= Date.now());

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (!current || busy) return;
    const invalid = validateProposalInput({ fee: Number(fee), note });
    if (invalid || !campaignId) { setError(invalid || "제안할 캠페인을 선택해 주세요."); return; }
    setBusy(true); setError(""); setSuccess("");
    try {
      const result = await matchingApi<{ offer: Offer }>("business/offers/propose/", csrf, {
        campaign_id: campaignId,
        channel_id: current.channel_id,
        proposed_fee: Number(fee),
        business_note: note.trim(),
      });
      setFee(""); setNote("");
      setSuccess("크리에이터에게 직접 제안을 보냈습니다. 응답이 오면 채팅에서 이어서 협의합니다.");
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
    <form className="market-filters" onSubmit={event => { event.preventDefault(); setAppliedKeyword(keyword); setAppliedFee([feeMin, feeMax]); setAppliedSubs(minSubs); resetPage(); }}>
      <Select id="discovery-campaign" label="제안 캠페인" value={campaignId} disabled={busy} onChange={value => { setCampaignId(value); resetPage(); }} options={proposable.map(campaign => ({ value: campaign.id, label: campaign.title || campaign.brand }))} placeholder="캠페인 선택" />
      <label className="filter-keyword">채널 검색<input value={keyword} disabled={busy} maxLength={120} onChange={e => setKeyword(e.target.value)} placeholder="채널명" /></label>
      <Select id="discovery-category" label="업종" value={category} disabled={busy} onChange={value => { setCategory(value); resetPage(); }} options={[{ value: "", label: "전체" }, ...CATEGORIES.map(value => ({ value, label: value }))]} />
      <Select id="discovery-format" label="콘텐츠 형식" value={format} disabled={busy} onChange={value => { setFormat(value); resetPage(); }} options={[{ value: "", label: "전체" }, ...CONTENT_FORMATS.map(option => ({ value: option.value, label: option.label }))]} />
      <label className="filter-budget">최소 예산<input type="number" min="0" value={feeMin} disabled={busy} onChange={e => setFeeMin(e.target.value)} placeholder="원" /></label>
      <label className="filter-budget">최대 예산<input type="number" min="0" value={feeMax} disabled={busy} onChange={e => setFeeMax(e.target.value)} placeholder="원" /></label>
      <label className="filter-budget">최소 구독자<input type="number" min="0" value={minSubs} disabled={busy} onChange={e => setMinSubs(e.target.value)} placeholder="명" /></label>
      <Select id="discovery-availability" label="가능 일정" value={availability} disabled={busy} onChange={value => { setAvailability(value); resetPage(); }} options={[{ value: "", label: "전체" }, ...AVAILABILITIES.map(value => ({ value, label: value }))]} />
      <Select id="discovery-ordering" label="정렬" value={ordering} disabled={busy} onChange={value => { setOrdering(value); resetPage(); }} options={DISCOVERY_ORDERINGS} />
      <label className="consent"><input type="checkbox" className="check" checked={hideContacted} disabled={busy} onChange={e => { setHideContacted(e.target.checked); resetPage(); }} /><span>제안 중인 크리에이터 제외</span></label>
      <button className="button quiet" type="submit" disabled={busy}>검색</button>
    </form>
    {!proposable.length ? <div className="setup-notice notice-action"><span>제안할 수 있는 직접 거래 캠페인이 없습니다. 의뢰를 작성하면 바로 이어서 제안할 수 있습니다.</span><button className="button primary" type="button" disabled={busy} onClick={onNew}>새 의뢰 만들기</button></div> : null}
    {loading ? <p role="status">크리에이터를 불러오고 있습니다…</p> : creators.length ? <div className="market-layout">
      <div className="market-list" role="group" aria-label="협업 가능 크리에이터 목록">
        <p className="small-muted">협업 가능 크리에이터 {number(total)}명</p>
        {creators.map(creator => <button key={creator.channel_id} type="button" disabled={busy} aria-pressed={creator.channel_id === selected} className={creator.channel_id === selected ? "market-item selected" : "market-item"} onClick={() => { setSelected(creator.channel_id); setMobileDetail(true); setError(""); setSuccess(""); setSuccessOffer(""); }}>
          <strong>{creator.title}</strong>
          <small>{creator.subscriber_count == null ? "구독자 비공개" : `구독자 ${number(creator.subscriber_count)}명`} · {creatorReputationLabel(creator.reputation)}</small>
          <span>{creator.categories.join(", ") || "업종 협의"} · {creator.formats.join(", ") || "형식 협의"}</span>
          {creator.my_proposal ? <em>제안 상태: {creator.my_proposal.status_label}</em> : null}
        </button>)}
        <nav className="market-pagination" aria-label="크리에이터 페이지">
          <button className="button quiet" disabled={busy || offset === 0} onClick={() => setOffset(previous => Math.max(0, previous - PAGE_SIZE))}>이전</button>
          <span>{Math.floor(offset / PAGE_SIZE) + 1} / {Math.max(1, Math.ceil(total / PAGE_SIZE))}</span>
          <button className="button quiet" disabled={busy || offset + PAGE_SIZE >= total} onClick={() => setOffset(previous => previous + PAGE_SIZE)}>다음</button>
        </nav>
      </div>
      {current ? <article className="matching-card market-detail">
        <button type="button" className="button quiet market-back" disabled={busy} onClick={() => setMobileDetail(false)}>← 크리에이터 목록</button>
        <div className="card-heading"><div className="channel-identity">{current.thumbnail ? <img className="channel-thumbnail" src={current.thumbnail} alt="" width={52} height={52} /> : null}<div><p className="eyebrow">{creatorReputationLabel(current.reputation)}</p><h3>{current.title}</h3></div></div><Badge tone="info">{current.formats[0] || "형식 협의"}</Badge></div>
        <p>{current.country ? countryLabel(current.country) : "국가 미설정"} · 구독자 {current.subscriber_count == null ? "비공개 또는 미제공" : `${number(current.subscriber_count)}명`} · 공개 영상 {number(current.video_count)}개 · 누적 조회수 {number(current.view_count)}회</p>
        <dl className="detail-list">{[["협업 가능 업종", current.categories.join(", ") || "협의"], ["가능한 콘텐츠 형식", current.formats.join(", ") || "협의"], ["희망 보수", current.maximum_fee ? `${number(current.minimum_fee)}~${number(current.maximum_fee)}원` : `${number(current.minimum_fee)}원~`], ["가능 일정", current.availability || "협의"], ["협업 조건", current.notes || "별도 안내 없음"]].map(([label, value]) => <div key={label}><dt>{label}</dt><dd className="preserve-text">{value}</dd></div>)}</dl>
        {current.youtube_id ? <a href={`https://www.youtube.com/channel/${encodeURIComponent(current.youtube_id)}`} target="_blank" rel="noreferrer">YouTube 채널 보기 ↗</a> : null}
        {proposed ? <div role="status" className="setup-notice notice-action"><span>제안 상태: {current.my_proposal!.status_label} · 채팅에서 크리에이터와 이어서 협의하세요.</span><button className="button primary" type="button" onClick={() => onOpenThread(`offer:${current.my_proposal!.offer_id}`)}>채팅에서 이어하기</button></div> : !campaignId ? <p className="setup-notice">제안할 캠페인을 먼저 선택해 주세요.</p> : <form className="matching-form" onSubmit={submit}>
          <h4>{current.my_proposal ? "다시 제안하기" : "이 크리에이터에게 제안하기"}</h4>
          <label>제안 보수(원)<input type="number" min="1" required value={fee} onChange={e => setFee(e.target.value)} /></label>
          <label>제안 메시지<textarea required maxLength={5000} value={note} onChange={e => setNote(e.target.value)} placeholder="캠페인 소개·협업 조건·일정 안내" /></label>
          <p className="action-consent">제안하면 {current.title}에게 캠페인 조건과 제안 메시지가 전달됩니다.</p>
          <div className="form-actions"><button className="button primary" type="submit" disabled={busy}>{busy ? "제안 중…" : "제안하기"}</button></div>
        </form>}
      </article> : null}
    </div> : error ? <button className="button quiet" onClick={() => setRetry(previous => previous + 1)}>다시 불러오기</button> : <div className="empty-report"><p>조건에 맞는 크리에이터가 없습니다.</p>{offset > 0 ? <button className="button quiet" onClick={() => setOffset(0)}>첫 페이지로</button> : <p>새 크리에이터가 협업에 참여하면 이곳에 표시됩니다.</p>}</div>}
  </section>;
}
