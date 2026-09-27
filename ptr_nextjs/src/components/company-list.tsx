"use client";

import { useEffect, useRef, useState } from "react";
import { channelTitle, number, type Channel } from "@/lib/creator-api";
import { matchingApi, type Advertiser, type Collaboration } from "@/lib/matching-api";
import { readAdvertiserParams, writeAdvertiserParams, type AdvertiserFilters } from "@/lib/advertiser-params";
import { safeExternalUrl } from "@/lib/external-links";
import { EmptyState, Modal, SectionHeader, Select } from "./ui";
import { DiscoveryIdentity, DiscoveryPagination, saveDiscoveryPosition, useDiscoveryPosition } from "./discovery-shared";
import { ProposalForm } from "./proposal-form";
import { guardNavigation } from "./use-unsaved-changes";

type Props = { channels: Channel[]; selectedChannel?: string; csrf: string; onChanged: () => Promise<void>; onOpenThread: (id: string) => void; onConnectChannel: () => void; onConfigureChannel: (id: string) => void };
export function CompanyList({ channels, selectedChannel, csrf, onChanged, onOpenThread, onConnectChannel, onConfigureChannel }: Props) {
  const [filters, setFilters] = useState<AdvertiserFilters>(() => readAdvertiserParams(new URLSearchParams(typeof window === "undefined" ? "" : window.location.search)));
  const [keyword, setKeyword] = useState(filters.keyword);
  const [companies, setCompanies] = useState<Advertiser[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  const [expanded, setExpanded] = useState("");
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
    const sync = () => { const params = new URLSearchParams(window.location.search); const next = readAdvertiserParams(params); setFilters(next); setKeyword(next.keyword); setExpanded(params.get("advertiser") || ""); };
    const initial = new URLSearchParams(window.location.search);
    const legacy = initial.get("opportunity") || "";
    setLegacyNotice(legacy.startsWith("campaign:") || initial.has("campaign"));
    if (legacy.startsWith("company:") && /^\d+$/.test(legacy.slice(8))) {
      void matchingApi<{ advertiser: Advertiser }>(`matching/companies/${legacy.slice(8)}/`).then(({ advertiser }) => {
        setKeyword(advertiser.name); setFilters({ keyword: advertiser.name, hideContacted: false, page: 1 }); setExpanded(advertiser.id);
        const linked = new URL(window.location.href); writeAdvertiserParams(linked, { keyword: advertiser.name, hideContacted: false, page: 1 }); linked.searchParams.set("advertiser", advertiser.id); window.history.replaceState(window.history.state, "", linked);
      }).catch(e => setError(e.message));
    } else setExpanded(initial.get("advertiser") || "");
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
  useDiscoveryPosition(loading, setExpanded);
  function update(patch: Partial<AdvertiserFilters>, page = false) {
    const next = { ...filters, ...patch, page: page ? patch.page || 1 : 1 };
    const url = new URL(window.location.href); writeAdvertiserParams(url, next); url.searchParams.delete("advertiser");
    if (page) window.history.pushState(null, "", url); else window.history.replaceState(window.history.state, "", url);
    setFilters(next); setExpanded(""); pageTurn.current = page;
  }
  function goPage(page: number) { update({ page }, true); }
  function toggleDetails(id: string) { const value = expanded === id ? "" : id; setExpanded(value); const url = new URL(window.location.href); if (value) url.searchParams.set("advertiser", value); else url.searchParams.delete("advertiser"); window.history.pushState(null, "", url); }
  function open(id: string) { saveDiscoveryPosition(expanded); onOpenThread(id); window.history.replaceState({ ...window.history.state, discoveryOrigin: true }, "", window.location.href); }
  return <section className="creator-market discovery" aria-label="탐색" ref={sectionRef}>
    <SectionHeader title="광고주 탐색" />
    {legacyNotice ? <p className="small-muted" role="status">캠페인 탐색이 광고주 탐색으로 변경되었습니다.</p> : null}
    <form className="discovery-toolbar" role="search" onSubmit={e => { e.preventDefault(); update({ keyword }); }}><div className="market-keyword-search"><label className="filter-keyword"><span className="sr-only">기업 검색</span><input value={keyword} maxLength={120} onChange={e => setKeyword(e.target.value)} placeholder="기업명·사업·제품 검색" /></label><button className="button quiet" type="submit">검색</button></div><label className="consent"><input className="check" type="checkbox" checked={filters.hideContacted} onChange={e => update({ hideContacted: e.target.checked })} /><span>진행 중 제외</span></label>{eligible.length > 1 ? <Select id="advertiser-channel" label="제안 채널" value={activeChannel} onChange={setSender} options={channels.filter(c => eligible.includes(c.id)).map(c => ({ value: c.id, label: channelTitle(c) }))} /> : null}</form>
    {profileError ? <p className="notice" role="alert">채널의 협업 조건을 확인하지 못했습니다. <button className="inline-action" onClick={() => setRetry(v => v + 1)}>다시 불러오기</button></p> : !checking && !activeChannel ? <p className="setup-notice">{channels.some(c => c.status === "CONNECTED") ? <button className="inline-action" onClick={() => onConfigureChannel(channels.find(c => c.status === "CONNECTED")!.id)}>역제안할 채널의 협업 조건 등록</button> : <button className="inline-action" onClick={onConnectChannel}>YouTube 채널 연결</button>}</p> : null}
    <p className="discovery-count" ref={countRef} tabIndex={-1}>광고주 {number(total)}곳{loading ? <span role="status"> · 불러오는 중…</span> : null}</p>
    {error ? <p className="notice" role="alert">{error} <button className="inline-action" onClick={() => setRetry(v => v + 1)}>다시 불러오기</button></p> : null}
    <div className="discovery-list" role="group" aria-label="광고주 목록" aria-busy={loading}>{companies.map(company => {
      const openDetails = expanded === company.id;
      const latest = company.evidence[0];
      return <article key={company.id} className={`discovery-row company-row advertiser-row${openDetails ? " expanded" : ""}`} data-market-key={company.id}>
        <div className="discovery-row-main"><DiscoveryIdentity name={company.name} image={company.logo_url} company /><p className="discovery-description">{company.description || company.products}</p>{latest ? <p className="small-muted">최근 PPL · {latest.title || latest.channel_name || latest.source_label}</p> : null}</div>
        <div className="discovery-actions"><button className="button quiet" aria-expanded={openDetails} aria-controls={`advertiser-${company.id}`} onClick={() => toggleDetails(company.id)}>기업 {openDetails ? "접기" : "보기"}</button><button className="button primary" disabled={loading || !!error || checking || !activeChannel || !company.eligible} onClick={() => company.contact_thread ? open(`${company.contact_thread.kind}:${company.contact_thread.id}`) : setPitch(company)}>{company.contact_thread ? "대화 이어가기" : company.eligible ? "역제안" : "확인 중"}</button></div>
        {openDetails ? <div id={`advertiser-${company.id}`} className="discovery-expanded"><p className="preserve-text">{company.products}</p>{safeExternalUrl(company.website) ? <a href={safeExternalUrl(company.website)!} target="_blank" rel="noopener noreferrer">공식 사이트 ↗</a> : null}<ul className="directory-evidence">{company.evidence.map((e, i) => <li key={i}><a href={safeExternalUrl(e.url) || undefined} target="_blank" rel="noopener noreferrer">{e.title || e.source_label} ↗</a><span>{e.channel_name}{e.published_on ? ` · 게시 ${e.published_on}` : ""} · 확인 {e.checked_on}</span></li>)}</ul></div> : null}
      </article>;
    })}{!loading && !error && !companies.length ? <EmptyState title="조건에 맞는 광고주가 없습니다" actions={<button className="button quiet" onClick={() => { setKeyword(""); update({ keyword: "", hideContacted: false }); }}>검색 조건 초기화</button>} /> : null}</div>
    <DiscoveryPagination page={filters.page} total={total} loading={loading} onPage={goPage} />
    {pitch ? <Modal title={`${pitch.name}에 역제안`} onClose={() => guardNavigation(() => setPitch(null))}><ProposalForm side="creator" csrf={csrf} channelId={activeChannel} advertiserId={pitch.id} onChanged={onChanged} onOpenThread={id => { setPitch(null); open(id); }} /></Modal> : null}
  </section>;
}
