"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { ArrowLeft, Check, Copy, RefreshCw } from "lucide-react";
import { api, ApiError } from "@/lib/api";

type Submission = { url: string; name: string; status: string; status_label: string; public_note: string; created_at: string; updated_at: string };
export function Receipt({ token }: { token: string }) {
  const [data, setData] = useState<Submission | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [copied, setCopied] = useState(false);
  const [copyError, setCopyError] = useState("");
  const [url, setUrl] = useState("");
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    let cancelled = false;
    setUrl(window.location.href); setBusy(true); setError("");
    api<Submission>(`submissions/${encodeURIComponent(token)}/`).then(data => { if (!cancelled) setData(data); })
      .catch(error => { if (!cancelled) setError(error instanceof ApiError && error.status === 404 ? "제출 내역을 찾을 수 없어요. 저장한 비공개 링크를 확인해주세요." : error.message); })
      .finally(() => { if (!cancelled) setBusy(false); });
    return () => { cancelled = true; };
  }, [token, retry]);

  async function copy() {
    try { await navigator.clipboard.writeText(url); setCopied(true); setCopyError(""); }
    catch { setCopyError("복사 권한이 없어요. 아래 링크를 선택해 직접 복사해주세요."); }
  }
  return <>
    <h1 className="page-title">첫 번째 연결이<br />시작됐어요.</h1>
    <p className="page-intro">제출해주신 제품은 운영팀이 직접 검토하여<br />Growth Grant 대상으로 선정할지 확인합니다.<br />선정된 제품에 한해 실제 사용자 연결과 성장 실험이 진행됩니다.</p>
    {error && <p className="error notice" role="alert">{error}</p>}
    {!data && busy && <p role="status">제출 정보를 확인하고 있어요…</p>}
    {data && <section className="receipt-panel" aria-label="제출한 제품 정보">
      <h2>제출한 제품 정보</h2><dl><div><dt>제출한 URL</dt><dd className="receipt-url">{data.url}</dd></div><div><dt>현재 상태</dt><dd><span className={`status status-${data.status}`}>{data.status_label}</span></dd></div></dl>
      <div className="receipt-note"><p>운영팀이 직접 검토하고, 적합한 제품을 선정하여 더 많은 사용자에게 연결합니다.</p>{data.public_note && <p className="operator-note">{data.public_note}</p>}</div>
      <div className="private-link"><h3>비공개 상태 링크</h3><p>아래 링크로 언제든지 제출 상태를 다시 확인할 수 있습니다.<br />링크를 가진 사람은 상태를 볼 수 있으니 안전하게 보관해주세요.</p><div className="copy-row"><input aria-label="비공개 상태 링크" value={url} readOnly onFocus={e => e.target.select()} /><button className="button secondary" onClick={copy}>{copied ? <Check size={16} /> : <Copy size={16} />}{copied ? "복사됨" : "복사하기"}</button></div><p role="status" className="small-text">{copied ? "비공개 링크를 복사했어요." : copyError}</p></div>
    </section>}
    <div className="receipt-actions"><Link className="text-link" href="/"><ArrowLeft size={17} /> 메인으로 돌아가기</Link><button className="text-link" disabled={busy} onClick={() => setRetry(retry + 1)}><RefreshCw size={15} className={busy ? "spin" : ""} /> 상태 새로고침</button></div>
  </>;
}
