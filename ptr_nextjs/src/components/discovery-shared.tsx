"use client";

import { createResizeObserver } from "./resize-observer";

import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { parseCompanyRegistrationParam, readMarketParams, writeMarketParams, type CompanyRegistration, type MarketUrlState } from "@/lib/market-params";
import { AUDIENCE_AGE_OPTIONS, PPL_TYPES } from "@/lib/matching-options";
import type { ContactThread, DiscoveryTarget } from "@/lib/matching-api";
import { directoryActionStarted, directoryExternalOpened } from "@/lib/directory-analytics";

import { IdentityAvatar as DiscoveryAvatar } from "./identity-avatar";
export { IdentityAvatar as DiscoveryAvatar } from "./identity-avatar";

export type DiscoveryFilters = MarketUrlState & { view: "campaign" | "company"; company: string; sender: string; ages: string[]; gender: string; registration: CompanyRegistration };
const positions = new Map<string, { top: number; expanded: string }>();
const locationKey = () => window.location.pathname + window.location.search;
export function saveDiscoveryPosition(expanded = "") {
  positions.set(locationKey(), { top: window.scrollY, expanded });
  if (positions.size > 30) positions.delete(positions.keys().next().value!);
}
export function useDiscoveryPosition(loading: boolean, setExpanded: (id: string) => void) {
  const restored = useRef(false);
  useLayoutEffect(() => {
    if (loading || restored.current) return;
    restored.current = true;
    const saved = positions.get(locationKey());
    if (!saved) return;
    setExpanded(saved.expanded);
    const frame = requestAnimationFrame(() => window.scrollTo({ top: saved.top, behavior: "instant" }));
    return () => cancelAnimationFrame(frame);
  }, [loading, setExpanded]);
}
export function useDiscoveryFilters(orderings: { value: string; label: string }[], fallback: string, role: "business" | "creator") {
  const read = (): DiscoveryFilters => {
    const params = new URLSearchParams(typeof window === "undefined" ? "" : window.location.search);
    if (role === "business") params.delete("campaign");
    return { ...readMarketParams(params, orderings.map(item => item.value), fallback, PPL_TYPES.map(item => item.value)), view: params.get("view") === "company" ? "company" : "campaign", company: params.get("company") || "", sender: params.get("sender") || "", ages: [...new Set(params.getAll("age"))].filter(age => AUDIENCE_AGE_OPTIONS.some(item => item.value === age)), gender: ["female", "male"].includes(params.get("gender") || "") ? params.get("gender")! : "all", registration: role === "creator" ? parseCompanyRegistrationParam(params.get("registration")) : "all" };
  };
  const [filters, setFilters] = useState(read);
  useEffect(() => {
    const sync = () => {
      if (role === "business") {
        const url = new URL(window.location.href);
        if (url.searchParams.has("campaign")) {
          url.searchParams.delete("campaign");
          window.history.replaceState(window.history.state, "", url);
        }
      }
      setFilters(read());
    };
    sync();
    window.addEventListener("popstate", sync);
    return () => window.removeEventListener("popstate", sync);
  }, [role]);
  function update(patch: Partial<DiscoveryFilters>, pageTurn = false) {
    const next = { ...filters, ...patch, campaign: role === "business" ? "" : patch.campaign ?? filters.campaign, page: pageTurn ? patch.page || 1 : 1 };
    const url = new URL(window.location.href);
    writeMarketParams(url, next, fallback);
    for (const key of ["view", "company", "sender", "age", "gender", "registration", "opportunity", "creator"]) url.searchParams.delete(key);
    if (next.view === "company") url.searchParams.set("view", next.view);
    if (role === "creator" && next.view === "company" && next.registration !== "all") url.searchParams.set("registration", next.registration);
    if (next.company) url.searchParams.set("company", next.company);
    if (next.sender) url.searchParams.set("sender", next.sender);
    for (const age of next.ages) url.searchParams.append("age", age);
    if (next.gender !== "all") url.searchParams.set("gender", next.gender);
    if (pageTurn) window.history.pushState(null, "", url);
    else window.history.replaceState(null, "", url);
    setFilters(next);
  }
  return { filters, update };
}
export function discoveryParams(filters: DiscoveryFilters, role: "creator" | "business") {
  const params = new URLSearchParams({ limit: "20", offset: String((filters.page - 1) * 20), ordering: filters.ordering });
  if (filters.keyword) params.set("keyword", filters.keyword);
  if (filters.min) params.set(role === "business" ? "fee_min" : "budget_min", filters.min);
  if (filters.max) params.set(role === "business" ? "fee_max" : "budget_max", filters.max);
  for (const type of filters.ppl) params.append("ppl_type", type);
  if (filters.hideContacted) params.set("hide_contacted", "1");
  if (role === "creator" && filters.company) params.set("company_id", filters.company);
  for (const age of filters.ages) params.append("age", age);
  if (filters.gender !== "all") params.set("gender", filters.gender);
  return params;
}
export function DiscoveryIdentity({ name, image, href, company, subtitle }: { name: string; image?: string | null; href?: string | null; company?: boolean; subtitle?: ReactNode }) {
  const content = <><DiscoveryAvatar src={image} name={name} company={company} /><span className="discovery-name"><strong><span className="discovery-name-label">{name}</span>{href ? <span className="discovery-external" aria-hidden="true">↗</span> : null}</strong>{subtitle ? <small>{subtitle}</small> : null}</span></>;
  return href ? <a className="discovery-identity" title={name} href={href} target="_blank" rel="noopener noreferrer" onClick={() => directoryExternalOpened(company ? "business" : "creator")}>{content}</a> : <div className="discovery-identity" title={name}>{content}</div>;
}
export function DiscoveryAmount({ label }: { label: string }) {
  const [minimum, maximum] = label.split("~");
  return <strong>{maximum ? <><span className="discovery-amount">{minimum}</span><wbr /><span className="discovery-amount">~{maximum}</span></> : <span className="discovery-amount">{label}</span>}</strong>;
}
export function DiscoveryRow({ className, itemKey, children }: { className: string; itemKey: string; children: ReactNode }) {
  const ref = useRef<HTMLElement>(null);
  const [widePrice, setWidePrice] = useState(false);
  useLayoutEffect(() => {
    const row = ref.current!;
    const amounts = [...row.querySelectorAll<HTMLElement>(".discovery-price .discovery-amount")];
    const measure = () => {
      const style = getComputedStyle(row);
      // The reserved track stays the same even when the price spans the whole row.
      const track = Number(style.getPropertyValue("--discovery-price-track"));
      const width = Number.parseFloat(style.gridTemplateColumns.split(" ")[track]);
      setWidePrice(amounts.some(amount => amount.getBoundingClientRect().width > width + .5));
    };
    const observer = createResizeObserver(measure);
    observer.observe(row);
    amounts.forEach(amount => observer.observe(amount));
    measure();
    return () => observer.disconnect();
  }, [children]);
  return <article ref={ref} className={className} data-market-key={itemKey} data-wide-price={widePrice || undefined}>{children}</article>;
}
export function openDiscoveryChat(target: DiscoveryTarget, contact: ContactThread | null | undefined, onOpen: (id: string) => void, expanded: string) {
  saveDiscoveryPosition(expanded);
  directoryActionStarted("chat");
  onOpen(contact ? `${contact.kind}:${contact.id}` : `draft:${encodeURIComponent(JSON.stringify(target))}`);
  window.history.replaceState({ ...window.history.state, discoveryOrigin: true }, "", window.location.href);
}
export function DiscoveryPagination({ page, total, loading, onPage }: { page: number; total: number; loading: boolean; onPage: (page: number) => void }) {
  return <nav className="market-pagination" aria-label="탐색 페이지"><button className="button quiet" disabled={loading || page <= 1} onClick={() => onPage(page - 1)}>이전</button><span>{page} / {Math.max(1, Math.ceil(total / 20))}</span><button className="button quiet" disabled={loading || page * 20 >= total} onClick={() => onPage(page + 1)}>다음</button></nav>;
}
export function DiscoveryFilterSummary({ filters, onReset }: { filters: DiscoveryFilters; onReset: () => void }) {
  const active = filters.keyword || filters.ppl.length || filters.min || filters.max || filters.hideContacted || filters.ages.length || filters.gender !== "all" || filters.company || filters.view === "company" && filters.registration !== "all";
  if (!active) return null;
  return <div className="discovery-applied" aria-label="적용한 검색 조건">{filters.view === "company" && filters.registration !== "all" ? <span>{filters.registration === "external" ? "미가입 기업" : "가입 광고주"}</span> : null}{filters.keyword ? <span>“{filters.keyword}”</span> : null}{filters.ppl.map(code => <span key={code}>{PPL_TYPES.find(p => p.value === code)?.label}</span>)}{filters.min || filters.max ? <span>{filters.min ? Number(filters.min).toLocaleString("ko-KR") : "0"}~{filters.max ? Number(filters.max).toLocaleString("ko-KR") : "제한 없음"}원</span> : null}{filters.hideContacted ? <span>진행 중 제외</span> : null}{filters.ages.map(age => <span key={age}>{AUDIENCE_AGE_OPTIONS.find(item => item.value === age)?.label}</span>)}{filters.gender !== "all" ? <span>{filters.gender === "female" ? "여성" : "남성"}</span> : null}{filters.company ? <span>선택한 광고주</span> : null}<button className="inline-action" type="button" onClick={onReset}>초기화</button></div>;
}
