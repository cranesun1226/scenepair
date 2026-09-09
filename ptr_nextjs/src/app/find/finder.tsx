"use client";

import { FormEvent, useEffect, useRef, useState } from "react";
import { useSearchParams } from "next/navigation";
import Link from "next/link";
import { ArrowUpRight, LoaderCircle, RotateCcw } from "lucide-react";
import { api, ApiError } from "@/lib/api";

type Choice = { value: string; label: string };
type Product = { id: string; name: string; tagline: string; category: string; reason: string; go_url: string };
type Visit = { id: string; campaign_name: string | null };

export function Finder() {
  const params = useSearchParams();
  const campaign = params.get("campaign") || "";
  const [options, setOptions] = useState<{ roles: Choice[]; needs: Choice[] } | null>(null);
  const [role, setRole] = useState("");
  const [need, setNeed] = useState("");
  const [visit, setVisit] = useState<Visit | null>(null);
  const [results, setResults] = useState<Product[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [inactive, setInactive] = useState(false);
  const [retry, setRetry] = useState(0);
  const resultHeading = useRef<HTMLHeadingElement>(null);
  const pendingVisit = useRef<{ key: string; promise: Promise<Visit> } | null>(null);

  useEffect(() => {
    let cancelled = false;
    setVisit(null); setError(""); setInactive(false); setResults(null);
    // Reuse an in-flight request through React Strict Mode's effect replay.
    const key = `${campaign}:${retry}`;
    if (pendingVisit.current?.key !== key) pendingVisit.current = { key, promise: api<Visit>("visits/", { campaign }) };
    Promise.all([api<{ roles: Choice[]; needs: Choice[] }>("options/"), pendingVisit.current.promise])
      .then(([choices, entry]) => { if (!cancelled) { setOptions(choices); setVisit(entry); } })
      .catch(error => { if (!cancelled) { setInactive(error instanceof ApiError && error.status === 404); setError(error instanceof ApiError && error.status === 404 ? "종료되었거나 사용할 수 없는 캠페인입니다." : error.message); } });
    return () => { cancelled = true; };
  }, [campaign, retry]);

  async function find(event: FormEvent) {
    event.preventDefault();
    if (!visit || busy) return;
    setBusy(true); setError("");
    try {
      const data = await api<{ results: Product[] }>("matches/", { visit: visit.id, role, need });
      setResults(data.results);
      setTimeout(() => resultHeading.current?.focus(), 0);
    } catch (error) {
      if (error instanceof ApiError && error.status === 410) setInactive(true);
      setError(error instanceof Error ? error.message : "제품을 찾지 못했어요.");
    } finally { setBusy(false); }
  }

  return <>
    <form className="finder-form" onSubmit={find}>
      <div className="question-grid">
        <div className="question"><label htmlFor="role">1. 어떤 역할을 하고 계신가요?</label>
          <select id="role" value={role} onChange={e => setRole(e.target.value)} required disabled={!visit || results !== null || busy}>
            <option value="">선택해주세요</option>{options?.roles.map(item => <option key={item.value} value={item.value}>{item.label}</option>)}
          </select>
        </div>
        <fieldset className="question"><legend>2. 어떤 제품이 필요하신가요?</legend><div className="need-options">
          {options?.needs.map(item => <label className={`need-option ${need === item.value ? "selected" : ""}`} key={item.value}>
            <input type="radio" name="need" value={item.value} checked={need === item.value} onChange={() => setNeed(item.value)} required disabled={!visit || results !== null || busy} /><span>{item.label}</span>
          </label>)}
          {!options && <span className="muted">선택 항목을 불러오고 있어요…</span>}
        </div></fieldset>
      </div>
      {results === null ? <button className="button full" disabled={!visit || busy || inactive}>{busy ? <><LoaderCircle className="spin" /> 제품을 찾고 있어요</> : "맞는 제품 찾기"}</button>
        : <button className="button full secondary" type="button" onClick={() => setRetry(retry + 1)}><RotateCcw size={17} /> 다른 조건으로 다시 찾기</button>}
    </form>
    {error && <div className="notice"><p className="error" role="alert">{error}</p>{inactive ? <Link className="text-link" href="/find">전체 제품에서 다시 찾기 <ArrowUpRight size={16} /></Link> : !visit && <button className="text-link" onClick={() => setRetry(retry + 1)}>다시 연결하기</button>}</div>}
    <section className="results" aria-live="polite"><div className="results-heading"><h2 ref={resultHeading} tabIndex={-1}>추천 결과</h2><span>{results === null ? "당신을 위한 제품을 소개합니다." : results.length === 0 ? "맞는 제품을 더 찾고 있어요." : `${results.length}개의 제품이 지금의 니즈와 맞아요.`}</span></div>
      {results === null ? <div className="empty-state"><span className="empty-symbol">↗</span><h3>작은 질문에서, 좋은 발견으로.</h3><p>역할과 필요한 제품을 선택하면<br />운영팀이 검토한 제품 중에서 찾아드려요.</p></div>
        : results.length === 0 ? <div className="empty-state"><span className="empty-symbol">↗</span><h3>아직 꼭 맞는 제품을 찾지 못했어요.</h3><p>선정 제품을 조금씩 늘리고 있어요.<br />다른 조건으로 찾아보거나 다음에 다시 방문해주세요.</p></div>
        : <div className="result-list">{results.map(product => <article className="product-row" key={product.id}>
          <div className="product-initial" aria-hidden="true">{product.name.replace("Example · ", "").charAt(0)}</div><div className="product-copy"><h3>{product.name}</h3><p>{product.tagline}</p><p className="match-reason">{product.reason}</p></div>
          <span className="category">{product.category}</span><a className="text-link" href={product.go_url} target="_blank" rel="noreferrer">제품 살펴보기 <ArrowUpRight size={17} /></a>
        </article>)}</div>}
    </section>
  </>;
}
