"use client";

import { useEffect, useRef, useState } from "react";
import { channelTitle, number, type Channel } from "@/lib/creator-api";
import { matchingApi, type Advertiser, type Collaboration } from "@/lib/matching-api";
import { readAdvertiserParams, writeAdvertiserParams, type AdvertiserFilters } from "@/lib/advertiser-params";
import { latestPplVideo, safeExternalUrl } from "@/lib/external-links";
import { directoryExternalOpened } from "@/lib/directory-analytics";
import { EmptyState, InfoTip, Modal, Select } from "./ui";
import { DiscoveryIdentity, DiscoveryPagination, saveDiscoveryPosition, useDiscoveryPosition } from "./discovery-shared";
import { ProposalForm } from "./proposal-form";
import { guardNavigation } from "./use-unsaved-changes";
import { AdvertiserPlaceholderRows } from "./advertiser-discovery-loading";

type Props = { channels: Channel[]; selectedChannel?: string; csrf: string; onChanged: () => Promise<void>; onOpenThread: (id: string) => void; onConnectChannel: () => void; onConfigureChannel: (id: string) => void };
export function CompanyList({ channels, selectedChannel, csrf, onChanged, onOpenThread, onConnectChannel, onConfigureChannel }: Props) {
  const [filters, setFilters] = useState<AdvertiserFilters>(() => readAdvertiserParams(new URLSearchParams(typeof window === "undefined" ? "" : window.location.search)));
  const [keyword, setKeyword] = useState(filters.keyword);
  const [companies, setCompanies] = useState<Advertiser[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  const [pitch, setPitch] = useState<Advertiser | null>(null);
  const [eligible, setEligible] = useState<string[]>([]);
  const [sender, setSender] = useState(selectedChannel || "");
  const [checking, setChecking] = useState(true);
  const [profileError, setProfileError] = useState(false);
  const [legacyNotice, setLegacyNotice] = useState(false);
  const sectionRef = useRef<HTMLElement>(null);
  const countRef = useRef<HTMLParagraphElement>(null);
  const pageTurn = useRef(false);
  const channelKey = JSON.stringify(channels.filter(c => c.status === "CONNECTED").map(c => c.id));
  const activeChannel = eligible.includes(sender) ? sender : eligible[0] || "";
  useEffect(() => {
    const sync = () => { const next = readAdvertiserParams(new URLSearchParams(window.location.search)); setFilters(next); setKeyword(next.keyword); };
    const initial = new URLSearchParams(window.location.search);
    const legacy = initial.get("opportunity") || "";
    setLegacyNotice(legacy.startsWith("campaign:") || initial.has("campaign"));
    if (legacy.startsWith("company:") && /^\d+$/.test(legacy.slice(8))) {
      void matchingApi<{ advertiser: Advertiser }>(`matching/companies/${legacy.slice(8)}/`).then(({ advertiser }) => {
        setKeyword(advertiser.name); setFilters({ keyword: advertiser.name, hideContacted: false, page: 1 });
        const linked = new URL(window.location.href); writeAdvertiserParams(linked, { keyword: advertiser.name, hideContacted: false, page: 1 }); linked.searchParams.set("advertiser", advertiser.id); window.history.replaceState(window.history.state, "", linked);
      }).catch(e => setError(e.message));
    }
    const url = new URL(window.location.href); writeAdvertiserParams(url, filters); window.history.replaceState(window.history.state, "", url);
    window.addEventListener("popstate", sync); return () => window.removeEventListener("popstate", sync);
  }, []);
  useEffect(() => {
    const controller = new AbortController(); setChecking(true);
    const ids = JSON.parse(channelKey) as string[];
    void Promise.allSettled(ids.map(id => matchingApi<{ profile: Collaboration }>(`matching/channels/${id}/profile/`, undefined, undefined, controller.signal))).then(results => {
      if (controller.signal.aborted) return;
      setProfileError(results.some(result => result.status === "rejected")); setEligible(ids.filter((_, i) => results[i].status === "fulfilled" && (results[i] as PromiseFulfilledResult<{ profile: Collaboration }>).value.profile.eligible)); setChecking(false);
    }); return () => controller.abort();
  }, [channelKey, retry]);
  const params = new URLSearchParams({ keyword: filters.keyword, ordering: "recent", limit: "20", offset: String((filters.page - 1) * 20) });
  if (filters.hideContacted) params.set("hide_contacted", "1");
  if (activeChannel) params.set("channel_id", activeChannel);
  const query = params.toString();
  useEffect(() => {
    if (checking) return;
    const controller = new AbortController(); setLoading(true); setError("");
    void matchingApi<{ advertisers: Advertiser[]; total: number }>(`matching/advertisers/?${query}`, undefined, undefined, controller.signal).then(r => { if (!controller.signal.aborted) { setCompanies(r.advertisers); setTotal(r.total); } }).catch(e => { if (!controller.signal.aborted) setError(e.message); }).finally(() => { if (!controller.signal.aborted) { setLoading(false); if (pageTurn.current) { pageTurn.current = false; sectionRef.current?.scrollIntoView({ block: "start" }); countRef.current?.focus({ preventScroll: true }); } } });
    return () => controller.abort();
  }, [query, retry, checking]);
  useDiscoveryPosition(loading);
  function update(patch: Partial<AdvertiserFilters>, page = false) {
    const next = { ...filters, ...patch, page: page ? patch.page || 1 : 1 };
    const url = new URL(window.location.href); writeAdvertiserParams(url, next); url.searchParams.delete("advertiser");
    if (page) window.history.pushState(null, "", url); else window.history.replaceState(window.history.state, "", url);
    setFilters(next); pageTurn.current = page;
  }
  function goPage(page: number) { update({ page }, true); }
  function open(id: string) { saveDiscoveryPosition(); onOpenThread(id); window.history.replaceState({ ...window.history.state, discoveryOrigin: true }, "", window.location.href); }
  return <section className="creator-market discovery advertiser-discovery" aria-label="탐색" ref={sectionRef}>
    <div className="section-header advertiser-heading"><h2>광고주 탐색</h2><p className="discovery-count" ref={countRef} tabIndex={-1}><span className="sr-only">광고주 </span>{loading && !companies.length ? "—" : `${number(total)}곳`}{loading ? <span className="sr-only" role="status">불러오는 중…</span> : null}</p></div>
    {legacyNotice ? <p className="small-muted" role="status">캠페인 탐색이 광고주 탐색으로 변경되었습니다.</p> : null}
    <form className="discovery-toolbar" role="search" onSubmit={e => { e.preventDefault(); update({ keyword }); }}><div className="market-keyword-search"><label className="filter-keyword"><span className="sr-only">기업 검색</span><input value={keyword} maxLength={120} onChange={e => setKeyword(e.target.value)} placeholder="기업명·사업·제품 검색" /></label><button className="button quiet" type="submit">검색</button></div><div className="advertiser-contact-filter"><label className="consent"><input className="check" type="checkbox" checked={filters.hideContacted} onChange={e => update({ hideContacted: e.target.checked })} /><span>진행 중 제외</span></label><InfoTip label="진행 중 제외 안내">내 계정의 모든 채널에서 문의·제안·협업이 진행 중인 기업을 숨깁니다.</InfoTip></div>{eligible.length > 1 ? <Select id="advertiser-channel" label="제안 채널" hideLabel inlineLabel="제안 채널" value={activeChannel} onChange={setSender} options={channels.filter(c => eligible.includes(c.id)).map(c => ({ value: c.id, label: channelTitle(c) }))} /> : null}</form>
    {profileError ? <p className="notice" role="alert">채널의 협업 조건을 확인하지 못했습니다. <button className="inline-action" onClick={() => setRetry(v => v + 1)}>다시 불러오기</button></p> : !checking && !activeChannel ? <p className="setup-notice">{channels.some(c => c.status === "CONNECTED") ? <button className="inline-action" onClick={() => onConfigureChannel(channels.find(c => c.status === "CONNECTED")!.id)}>역제안할 채널의 협업 조건 등록</button> : <button className="inline-action" onClick={onConnectChannel}>YouTube 채널 연결</button>}</p> : null}
    {error ? <p className="notice" role="alert">{error} <button className="inline-action" onClick={() => setRetry(v => v + 1)}>다시 불러오기</button></p> : null}
    <div className="discovery-list" role="group" aria-label="광고주 목록" aria-busy={loading}>{loading && !companies.length ? <AdvertiserPlaceholderRows /> : null}{companies.map(company => {
      const website = safeExternalUrl(company.website);
      const latest = latestPplVideo(company.evidence);
      const videoLabel = latest ? `${latest.published_on ? "최근 PPL" : "PPL 영상"}: ${latest.title.trim() || "YouTube 영상"}` : "";
      const videoText = latest?.title.trim() ? videoLabel : "PPL 영상";
      const description = [...new Set([company.description.trim(), company.products.trim()].filter(Boolean))].join(" · ");
      return <article key={company.id} className="discovery-row company-row advertiser-row" data-market-key={company.id}>
        <div className="discovery-row-main">
          <DiscoveryIdentity name={company.name} image={company.logo_url} company />
          {description ? <p className="discovery-description" title={description}>{description}</p> : null}
        </div>
        <div className="advertiser-links">
          {website ? <a href={website} target="_blank" rel="noopener noreferrer" aria-label="공식 사이트" onClick={() => directoryExternalOpened("business")}><span>사이트</span><span aria-hidden="true">↗</span></a> : null}
          {latest ? <a className="advertiser-video" href={safeExternalUrl(latest.url)!} target="_blank" rel="noopener noreferrer" aria-label={videoLabel} title={videoLabel} onClick={() => directoryExternalOpened("business")}><span className="advertiser-link-label advertiser-video-title">{videoText}</span><span className="advertiser-video-compact" aria-hidden="true">PPL 영상</span><span aria-hidden="true">↗</span></a> : null}
        </div>
        <div className="discovery-actions"><button className="button primary" disabled={loading || !!error || checking || !activeChannel || !company.eligible} onClick={() => company.contact_thread ? open(`${company.contact_thread.kind}:${company.contact_thread.id}`) : setPitch(company)}>{company.contact_thread ? "대화 이어가기" : company.eligible ? "역제안" : "확인 중"}</button></div>
      </article>;
    })}{!loading && !error && !companies.length ? <EmptyState title="조건에 맞는 광고주가 없습니다" actions={<button className="button quiet" onClick={() => { setKeyword(""); update({ keyword: "", hideContacted: false }); }}>검색 조건 초기화</button>} /> : null}</div>
    <DiscoveryPagination page={filters.page} total={total} loading={loading} onPage={goPage} />
    {pitch ? <Modal title={`${pitch.name}에 역제안`} onClose={() => guardNavigation(() => setPitch(null))}><ProposalForm side="creator" csrf={csrf} channelId={activeChannel} advertiserId={pitch.id} onChanged={onChanged} onOpenThread={id => { setPitch(null); open(id); }} /></Modal> : null}
  </section>;
}
