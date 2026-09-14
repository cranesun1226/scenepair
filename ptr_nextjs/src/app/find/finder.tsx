"use client";

import { FormEvent, useEffect, useRef, useState } from "react";
import { useSearchParams } from "next/navigation";
import Link from "next/link";
import { ArrowRight, ArrowUpRight, BarChart3, Check, Circle, Code2, LoaderCircle, Megaphone, MessageCircle, Paintbrush, RotateCcw, Search, Zap } from "lucide-react";
import { api, ApiError } from "@/lib/api";

type Choice = { value: string; label: string };
type Product = { id: string; name: string; tagline: string; category: string; reason: string; go_url: string };
type Visit = { id: string; campaign_name: string | null };
type Alternative = { role: string; role_label: string; need: string; need_label: string; count: number };
type MatchResponse = { results: Product[]; alternatives: Alternative[] };
type SearchIssue = "campaign-ended" | "expired" | "conflict" | "temporary" | null;

export function Finder() {
  const params = useSearchParams();
  const campaign = params.get("campaign") || "";
  const tracking = params.get("tracking") || null;
  const [options, setOptions] = useState<{ roles: Choice[]; needs: Choice[] } | null>(null);
  const [role, setRole] = useState("");
  const [need, setNeed] = useState("");
  const [visit, setVisit] = useState<Visit | null>(null);
  const [results, setResults] = useState<Product[] | null>(null);
  const [alternatives, setAlternatives] = useState<Alternative[]>([]);
  const [busy, setBusy] = useState(false);
  const [prepareError, setPrepareError] = useState<"campaign" | "temporary" | null>(null);
  const [searchIssue, setSearchIssue] = useState<SearchIssue>(null);
  const [searchMessage, setSearchMessage] = useState("");
  const [roleError, setRoleError] = useState("");
  const [needError, setNeedError] = useState("");
  const [retry, setRetry] = useState(0);
  const roleSelect = useRef<HTMLInputElement>(null);
  const firstNeed = useRef<HTMLInputElement>(null);
  const resultHeading = useRef<HTMLHeadingElement>(null);
  const pendingVisit = useRef<{ key: string; promise: Promise<Visit> } | null>(null);
  const clientEventId = useRef(crypto.randomUUID());

  useEffect(() => {
    let cancelled = false;
    setVisit(null);
    setPrepareError(null);
    setSearchIssue(null);
    setSearchMessage("");
    setResults(null);
    setAlternatives([]);
    const key = `${campaign}:${tracking || ""}:${retry}`;
    if (pendingVisit.current?.key !== key) pendingVisit.current = { key, promise: api<Visit>("visits/", { campaign, tracking, client_event_id: clientEventId.current }) };
    Promise.all([api<{ roles: Choice[]; needs: Choice[] }>("options/"), pendingVisit.current.promise])
      .then(([choices, entry]) => { if (!cancelled) { setOptions(choices); setVisit(entry); } })
      .catch((error) => { if (!cancelled) setPrepareError(error instanceof ApiError && error.status === 404 && Boolean(campaign) ? "campaign" : "temporary"); });
    return () => { cancelled = true; };
  }, [campaign, retry, tracking]);

  function issueFor(error: unknown): SearchIssue {
    if (!(error instanceof ApiError)) return "temporary";
    if (error.status === 410) return "campaign-ended";
    if (error.status === 404) return "expired";
    if (error.status === 409) return "conflict";
    return "temporary";
  }

  async function requestMatch() {
    if (!visit || busy) return;
    setBusy(true);
    setSearchIssue(null);
    try {
      const data = await api<MatchResponse>("matches/", { visit: visit.id, role, need });
      setResults(data.results);
      setAlternatives(data.alternatives);
      requestAnimationFrame(() => resultHeading.current?.focus());
    } catch (error) {
      setSearchIssue(issueFor(error));
      setSearchMessage(error instanceof Error ? error.message : "요청을 처리하지 못했어요. 잠시 후 다시 시도해주세요.");
    } finally {
      setBusy(false);
    }
  }

  async function find(event: FormEvent) {
    event.preventDefault();
    if (busy || !visit) return;
    setRoleError("");
    setNeedError("");
    if (!role) {
      setRoleError("역할을 선택해주세요.");
      roleSelect.current?.focus();
      return;
    }
    if (!need) {
      setNeedError("필요한 일을 선택해주세요.");
      firstNeed.current?.focus();
      return;
    }
    await requestMatch();
  }

  async function findAlternative(alternative: Alternative) {
    if (busy) return;
    setBusy(true);
    setSearchIssue(null);
    setSearchMessage("");
    try {
      const eventId = crypto.randomUUID();
      clientEventId.current = eventId;
      const entry = await api<Visit>("visits/", { client_event_id: eventId });
      const data = await api<MatchResponse>("matches/", { visit: entry.id, role: alternative.role, need: alternative.need });
      setVisit(entry);
      setRole(alternative.role);
      setNeed(alternative.need);
      setResults(data.results);
      setAlternatives(data.alternatives);
      requestAnimationFrame(() => resultHeading.current?.focus());
    } catch (error) {
      setSearchIssue(issueFor(error));
      setSearchMessage(error instanceof Error ? error.message : "요청을 처리하지 못했어요. 잠시 후 다시 시도해주세요.");
    } finally {
      setBusy(false);
    }
  }

  function restart() { setResults(null); setAlternatives([]); setVisit(null); clientEventId.current = crypto.randomUUID(); setRetry(value => value + 1); }
  function changeCondition() { if (results !== null || searchIssue === "conflict") restart(); }
  const preparing = !visit && !prepareError;
  const formDisabled = preparing || Boolean(prepareError) || busy;

  return <>
    <form className="finder-form" onSubmit={find} noValidate>
      <div className="question-grid">
        <fieldset className="question">
          <legend><span className="question-number">01</span>어떤 역할인가요?</legend>
          <div className="role-options">
            {options?.roles.map((item, index) => <label className={`need-option ${role === item.value ? "selected" : ""}`} key={item.value}>
              <input ref={index === 0 ? roleSelect : undefined} type="radio" name="role" value={item.value} checked={role === item.value} onChange={() => { changeCondition(); setRole(item.value); setRoleError(""); }} disabled={formDisabled} aria-invalid={Boolean(roleError)} aria-describedby={roleError ? "role-error" : undefined} />
              <span>{role === item.value ? <Check aria-hidden="true" /> : <Circle aria-hidden="true" />}{item.label}</span>
            </label>)}
          </div>
          {roleError && <p className="field-error" id="role-error" role="alert">{roleError}</p>}
        </fieldset>
        <fieldset className="question">
          <legend><span className="question-number">02</span>어떤 일이 필요한가요?</legend>
          <div className="need-options">
            {options?.needs.map((item, index) => <label className={`need-option ${need === item.value ? "selected" : ""}`} key={item.value}>
              <input ref={index === 0 ? firstNeed : undefined} type="radio" name="need" value={item.value} checked={need === item.value} onChange={() => { changeCondition(); setNeed(item.value); setNeedError(""); }} disabled={formDisabled} aria-invalid={Boolean(needError)} aria-describedby={needError ? "need-error" : undefined} />
              <span>{need === item.value ? <Check aria-hidden="true" /> : <NeedIcon value={item.value} />}{item.label}</span>
            </label>)}
          </div>
          {needError && <p className="field-error" id="need-error" role="alert">{needError}</p>}
        </fieldset>
      </div>
      {preparing && <p className="preparing" role="status">선택 항목을 불러오는 중…</p>}
      {results === null
        ? <button className="button full" disabled={formDisabled}>{busy ? <><LoaderCircle className="spin" aria-hidden="true" />제품을 찾는 중…</> : <>내게 맞는 제품 찾기 <ArrowRight aria-hidden="true" /></>}</button>
        : <p className="finder-change-hint">다른 조건을 바로 선택해 다시 찾아볼 수 있어요.</p>}
    </form>

    {prepareError && <div className="notice" role="alert">
      <p>{prepareError === "campaign" ? "이 제품 소개는 종료되었거나 이용할 수 없어요." : "제품 찾기를 준비하지 못했어요. 다시 시도해주세요."}</p>
      {prepareError === "campaign" ? <Link className="text-link" href="/find">다른 제품 찾기</Link> : <button className="text-link" type="button" onClick={restart}>다시 시도</button>}
    </div>}

    {searchIssue && <div className="notice" role="alert">
      <p>{searchIssue === "campaign-ended" ? "이 제품 소개가 종료됐어요." : searchIssue === "expired" ? "찾기 시간이 만료됐어요. 다시 시작해주세요." : searchIssue === "conflict" ? "조건을 바꾸려면 다시 시작해주세요." : searchMessage}</p>
      {searchIssue === "campaign-ended" ? <Link className="text-link" href="/find">다른 제품 찾기</Link> : <button className="text-link" type="button" onClick={searchIssue === "temporary" ? () => void requestMatch() : restart}>{searchIssue === "expired" ? "다시 시작" : searchIssue === "conflict" ? "조건 바꾸기" : "다시 시도"}</button>}
    </div>}

    {results !== null && <section className="results" aria-live="polite">
      <div className="results-heading"><h2 ref={resultHeading} tabIndex={-1}>추천 제품</h2><span>{results.length}개</span></div>
      {results.length === 0 ? <div className="empty-state"><Search className="empty-icon" aria-hidden="true" /><h3>아직 딱 맞는 제품을 찾지 못했어요.</h3>{alternatives.length > 0 ? <><p>현재 소개 중인 제품이 있는 가까운 조건으로 바로 확인해보세요.</p><div className="finder-alternatives" aria-label="가까운 조건">{alternatives.map(alternative => <button type="button" className="button secondary" disabled={busy} key={`${alternative.role}-${alternative.need}`} onClick={() => void findAlternative(alternative)}><span>{alternative.role_label} · {alternative.need_label}</span><small>{alternative.count}개</small></button>)}</div></> : <p>현재 소개 중인 제품이 아직 없어요. 다른 조건으로 다시 찾아보세요.</p>}<button type="button" className="text-link" onClick={() => roleSelect.current?.focus()}>조건 직접 고르기 <RotateCcw aria-hidden="true" /></button></div> : <div className="result-list">{results.map(product => <article className="product-row" key={product.id}>
        <div className="product-initial" aria-hidden="true">{product.name.charAt(0)}</div>
        <div className="product-copy"><h3>{product.name}</h3><p>{product.tagline}</p><p className="match-reason">{product.reason}</p></div>
        <div className="product-meta"><span className="category">{product.category}</span><a className="text-link" href={product.go_url} target="_blank" rel="noopener noreferrer">제품 보기 <ArrowUpRight aria-hidden="true" /><span className="sr-only">새 탭에서 열림</span></a></div>
      </article>)}</div>}
    </section>}
  </>;
}

function NeedIcon({ value }: { value: string }) {
  const icons: Record<string, typeof Zap> = { productivity: Zap, marketing: Megaphone, development: Code2, design: Paintbrush, communication: MessageCircle, data: BarChart3 };
  const Icon = icons[value] || Search;
  return <Icon aria-hidden="true" />;
}
