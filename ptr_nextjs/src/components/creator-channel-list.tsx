"use client";

import { useEffect, useRef, useState } from "react";
import { number, timestamp } from "@/lib/creator-api";
import { ageGroupLabel, genderLabel, countryLabel } from "@/lib/creator-labels";
import { youtubeChannelUrl } from "@/lib/external-links";
import { matchingApi, type BusinessCreator, type CreatorChannel } from "@/lib/matching-api";
import { AUDIENCE_AGE_OPTIONS, PPL_TYPES, cpvLabel, feeWonLabel, parseAudience } from "@/lib/matching-options";
import { CampaignPicker, type CampaignOption } from "./campaign-picker";
import { FeeRangePicker } from "./fee-range";
import { Chips, EmptyState, SectionHeader, Select, InfoTip } from "./ui";
import { DiscoveryAmount, DiscoveryFilterSummary, DiscoveryIdentity, DiscoveryPagination, DiscoveryRow, discoveryParams, openDiscoveryChat, useDiscoveryFilters, useDiscoveryPosition } from "./discovery-shared";

const ORDERINGS = [{ value: "updated", label: "최신 조건 순" }, { value: "fee_asc", label: "보수 낮은 순" }, { value: "fee_desc", label: "보수 높은 순" }, { value: "cpv_asc", label: "참고 CPV 낮은 순" }, { value: "cpv_desc", label: "참고 CPV 높은 순" }, { value: "target_share_desc", label: "타깃 비중 높은 순" }, { value: "target_cpv_asc", label: "타깃 CPV 낮은 순" }];

export function CreatorChannelList({ onOpenThread }: { csrf: string; onChanged: () => Promise<void>; onOpenThread: (id: string) => void }) {
  const { filters, update } = useDiscoveryFilters(ORDERINGS, "updated");
  const [filtersOpen, setFiltersOpen] = useState(false);
  const [keyword, setKeyword] = useState(filters.keyword);
  const [rows, setRows] = useState<BusinessCreator[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  const [expanded, setExpanded] = useState("");
  const [analytics, setAnalytics] = useState<boolean | null>(null);
  const sectionRef = useRef<HTMLElement>(null);
  const countRef = useRef<HTMLParagraphElement>(null);
  const pageTurn = useRef(false);
  const [selectedCampaign, setSelectedCampaign] = useState<CampaignOption | null>(null);
  const campaignId = filters.campaign;
  const targetReady = analytics === true && filters.ages.length > 0;
  const orderings = targetReady ? ORDERINGS : ORDERINGS.filter(item => !item.value.startsWith("target_"));
  const effectiveSort = !filters.ages.length || analytics === false ? filters.ordering.startsWith("target_") ? "updated" : filters.ordering : filters.ordering;
  const params = discoveryParams({ ...filters, campaign: campaignId, ordering: effectiveSort }, "business");
  const legacy = typeof window === "undefined" ? "" : new URLSearchParams(window.location.search).get("creator") || "";
  if (legacy) params.set("channel_id", legacy.split(":")[0]);
  const query = params.toString();
  useEffect(() => setKeyword(filters.keyword), [filters.keyword]);
  useEffect(() => {
    const controller = new AbortController();
    setLoading(true); setError("");
    void matchingApi<{ creators: BusinessCreator[]; total: number; analytics_enabled: boolean }>(`business/creators/?${query}`, undefined, undefined, controller.signal).then(result => {
      if (controller.signal.aborted) return;
      setRows(result.creators); setTotal(result.total); setAnalytics(result.analytics_enabled);
    }).catch(e => { if (!controller.signal.aborted) setError(e.message); }).finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [query, retry]);
  useDiscoveryPosition(loading, setExpanded);
  useEffect(() => { if (!loading && pageTurn.current) { pageTurn.current = false; countRef.current?.focus({ preventScroll: true }); } }, [loading]);
  function reset() { setKeyword(""); setExpanded(""); update({ keyword: "", ppl: [], min: "", max: "", hideContacted: false, ages: [], gender: "all", company: "" }); }
  function goPage(page: number) { setExpanded(""); pageTurn.current = true; update({ page }, true); sectionRef.current?.scrollIntoView({ block: "start" }); }
  const extraCount = Number(!!filters.min || !!filters.max) + Number(filters.hideContacted) + Number(filters.ages.length > 0) + Number(filters.gender !== "all");
  const campaignAudience = parseAudience(selectedCampaign?.audience || "");
  return <section ref={sectionRef} className="creator-market discovery" aria-label="탐색">
    <SectionHeader title="인플루언서 탐색" />
    <form className="discovery-toolbar" role="search" aria-label="검색 조건" onSubmit={event => { event.preventDefault(); setExpanded(""); update({ keyword }); }}>
      <div className="market-keyword-search"><label className="filter-keyword"><span className="sr-only">검색</span><input value={keyword} maxLength={120} onChange={event => setKeyword(event.target.value)} placeholder="채널명 검색" /></label><button className="button quiet" type="submit">검색</button></div>
      <Select id="discovery-ordering" label="정렬" hideLabel value={effectiveSort} onChange={ordering => update({ ordering })} options={orderings} />
      <button type="button" className="button quiet filter-toggle" aria-expanded={filtersOpen} aria-controls="discovery-filter-panel" onClick={() => setFiltersOpen(previous => !previous)}>필터{extraCount ? ` · ${extraCount}` : ""}<span className="disclosure-caret" aria-hidden="true">⌄</span></button>
    </form>
    {filtersOpen ? <div id="discovery-filter-panel" className="discovery-filter-panel"><div className="discovery-filter-body">
        <FeeRangePicker label="희망 보수" value={{ min: filters.min, max: filters.max }} resetLabel="전체" onChange={range => update(range)} />
        {analytics ? <div className="discovery-target"><span className="chip-label">목표 연령 · 18세 이상</span><Chips label="목표 연령" options={AUDIENCE_AGE_OPTIONS} values={filters.ages} onChange={ages => update({ ages })} /><Select id="discovery-target-gender" label="목표 성별" value={filters.gender} onChange={gender => update({ gender })} options={[{ value: "all", label: "전체" }, { value: "female", label: "여성" }, { value: "male", label: "남성" }]} />{campaignAudience.ages.length ? <button type="button" className="inline-action" onClick={() => update({ ages: AUDIENCE_AGE_OPTIONS.filter(item => campaignAudience.ages.includes(item.label)).map(item => item.value), gender: campaignAudience.gender === "여성" ? "female" : campaignAudience.gender === "남성" ? "male" : "all" })}>캠페인 타깃 적용</button> : null}</div> : null}
        <label className="consent"><input type="checkbox" className="check" checked={filters.hideContacted} onChange={event => update({ hideContacted: event.target.checked })} /><span>진행 중 제외</span></label>
      </div></div> : null}
    <div className="discovery-heading-tools"><div className="discovery-types"><button className={`chip${filters.ppl.length ? "" : " active"}`} type="button" aria-pressed={!filters.ppl.length} onClick={() => update({ ppl: [] })}>전체</button><Chips label="PPL 유형" options={PPL_TYPES} values={filters.ppl} onChange={ppl => update({ ppl })} /></div><CampaignPicker value={campaignId} onChange={campaign => update({ campaign })} onSelected={setSelectedCampaign} /></div>
    <DiscoveryFilterSummary filters={filters} onReset={reset} />
    <div className="discovery-list-heading"><p className="discovery-count" ref={countRef} tabIndex={-1}>PPL {number(total)}개{loading ? <span role="status"> · 불러오는 중…</span> : null}</p><span className="metric-definition">참고 CPV <InfoTip label="참고 CPV 정의">확정가 ÷ 최근 공개 영상 평균 조회수. 실제 광고 비용과 다를 수 있습니다.</InfoTip>{analytics ? <>타깃 CPV <InfoTip label="타깃 CPV 정의">평균 조회수에 90일 시청자 비중을 반영한 예상 타깃 조회당 비용입니다.</InfoTip></> : null}</span></div>
    {error ? <div className="notice" role="alert">{error} <button className="inline-action" onClick={() => setRetry(v => v + 1)}>다시 불러오기</button></div> : null}
    <div className="discovery-list" role="group" aria-label="협업 가능 인플루언서 목록" aria-busy={loading}>
      {rows.map(row => {
        const key = `${row.channel_id}:${row.ppl_type}`;
        const open = expanded === key;
        return <DiscoveryRow key={key} className={`discovery-row creator-row${open ? " expanded" : ""}`} itemKey={key}>
          <div className="discovery-row-main"><DiscoveryIdentity name={row.title} image={row.thumbnail} href={youtubeChannelUrl(row.youtube_id)} subtitle={<>구독자 <span className="discovery-subscriber-count">{row.subscriber_count == null ? "비공개" : `${number(row.subscriber_count)}명`}</span></>} /><p className="discovery-description">평균 조회 {row.avg_views == null ? "집계 전" : `${number(row.avg_views)}회`}{row.reputation?.completed_collabs ? ` · 협업 ${row.reputation.completed_collabs}회` : ""}</p></div>
          <div className="discovery-price"><span className="discovery-type">{row.ppl_type_label}</span><DiscoveryAmount label={feeWonLabel(row.price) || "보수 협의"} /><small>확정가</small></div>
          <div className="discovery-metric"><span>{targetReady ? "타깃 CPV 추정" : "참고 CPV"}</span><strong>{(targetReady ? row.target_cpv : row.cpv) == null ? "산정 전" : cpvLabel(targetReady ? row.target_cpv! : row.cpv!)}</strong>{targetReady ? <small>타깃 비중 {row.target_share == null ? "미제공" : `${number(row.target_share, 1)}%`}</small> : null}</div>
          <div className="discovery-actions"><button className="button quiet" type="button" aria-expanded={open} aria-controls={`channel-${key}`} onClick={() => setExpanded(open ? "" : key)}>성과 {open ? "접기" : "보기"}</button><button className="button primary" disabled={loading || !!error || (row.eligible === false && !row.contact_thread)} onClick={() => openDiscoveryChat({ channel_id: row.channel_id, campaign_id: campaignId || null, ppl_type: row.ppl_type }, row.contact_thread, onOpenThread, expanded)}>{row.contact_thread ? "대화 이어가기" : row.eligible === false ? "재연결 대기" : "채팅하기"}</button></div>
          {open ? <div id={`channel-${key}`} className="discovery-expanded"><ChannelDetail channelId={row.channel_id} ages={filters.ages} gender={filters.gender} analytics={!!analytics} /></div> : null}
        </DiscoveryRow>;
      })}
      {!loading && !error && !rows.length ? <EmptyState title="조건에 맞는 인플루언서가 없습니다" actions={<button className="button quiet" onClick={reset}>검색 조건 초기화</button>} /> : null}
    </div>
    <DiscoveryPagination page={filters.page} total={total} loading={loading} onPage={goPage} />
  </section>;
}

function ChannelDetail({ channelId, ages, gender, analytics }: { channelId: string; ages: string[]; gender: string; analytics: boolean }) {
  const [channel, setChannel] = useState<CreatorChannel | null>(null);
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  const params = new URLSearchParams();
  for (const age of ages) params.append("age", age);
  if (gender !== "all") params.set("gender", gender);
  const query = params.toString();
  useEffect(() => {
    const controller = new AbortController();
    setChannel(null); setError("");
    void matchingApi<{ creator: CreatorChannel }>(`business/creators/${channelId}/?${query}`, undefined, undefined, controller.signal).then(result => { if (!controller.signal.aborted) setChannel(result.creator); }).catch(e => { if (!controller.signal.aborted) setError(e.message); });
    return () => controller.abort();
  }, [channelId, query, retry]);
  if (error) return <p role="alert">{error} <button className="inline-action" onClick={() => setRetry(v => v + 1)}>다시 불러오기</button></p>;
  if (!channel) return <p role="status">채널 정보를 불러오고 있습니다…</p>;
  const reports = channel.reports || {};
  const matrix = [...(reports.demographics_90?.rows || [])].sort((a, b) => String(a.ageGroup).localeCompare(String(b.ageGroup)) || String(a.gender).localeCompare(String(b.gender)));
  return <div className="discovery-channel-detail">
    <p className="small-muted">공개 영상 {number(channel.video_count)}개{channel.avg_views_at ? ` · 평균 조회수 갱신 ${timestamp(channel.avg_views_at)}` : ""}</p>
    {analytics && Object.keys(reports).length ? <>
      <section><h4>최근 성과</h4><div className="discovery-report-summary">{([28, 90] as const).map(period => { const report = reports[`summary_${period}`]; return report ? <p key={period}>최근 {period}일 <strong>{report.rows[0]?.views == null ? "미제공" : `${number(report.rows[0].views)}회 조회`}</strong></p> : null; })}</div></section>
      {matrix.length ? <section><h4>연령·성별 · 90일</h4><p className="small-muted">로그인 시청자 비율 · 수집 {timestamp(reports.demographics_90?.collected_at)}</p><div className="discovery-demographics">{matrix.map((row, i) => <span key={i}>{ageGroupLabel(String(row.ageGroup))} {genderLabel(String(row.gender))} <strong>{number(row.viewerPercentage, 1)}%</strong></span>)}</div></section> : null}
      {reports.countries_90?.rows.length ? <section><h4>국가별 조회 · 90일</h4><div className="discovery-demographics">{reports.countries_90.rows.slice(0, 8).map((row, i) => <span key={i}>{countryLabel(String(row.country))} <strong>{number(row.views)}회</strong></span>)}</div></section> : null}
    </> : <p className="small-muted">추가 시청자 통계는 현재 제공되지 않습니다.</p>}
    <section><h4>최근 공개 영상</h4>{channel.videos?.length ? <ul className="discovery-videos">{channel.videos.map(video => <li key={video.youtube_id}><a href={`https://www.youtube.com/watch?v=${encodeURIComponent(video.youtube_id)}`} target="_blank" rel="noopener noreferrer">{video.title} ↗</a><span>{video.view_count == null ? "조회수 미제공" : `${number(video.view_count)}회`}</span></li>)}</ul> : <p className="small-muted">아직 공개 영상 정보가 없습니다.</p>}</section>
  </div>;
}
