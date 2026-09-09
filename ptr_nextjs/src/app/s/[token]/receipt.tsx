"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { Check, Copy, RefreshCw } from "lucide-react";
import { api, ApiError } from "@/lib/api";
import { getMe } from "@/lib/auth";

type Submission = { url: string; name: string; status: string; status_label: string; public_note: string; created_at: string; updated_at: string };
const statuses: Record<string, { label: string; description: string }> = {
  pending: { label: "검토 대기", description: "운영팀의 검토를 기다리고 있어요." },
  reviewing: { label: "검토 중", description: "운영팀이 제품을 살펴보고 있어요." },
  selected: { label: "선정", description: "성장 실험 대상으로 선정됐어요." },
  declined: { label: "이번 선정 보류", description: "이번 성장 실험에는 선정되지 않았어요." },
};

export function Receipt({ token }: { token: string }) {
  const [data, setData] = useState<Submission | null>(null);
  const dataRef = useRef<Submission | null>(null);
  const [initialBusy, setInitialBusy] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState("");
  const [copied, setCopied] = useState(false);
  const [copyError, setCopyError] = useState("");
  const [receiptUrl, setReceiptUrl] = useState("");
  const [authenticated, setAuthenticated] = useState(false);
  const [claimStatus, setClaimStatus] = useState("");
  const copyTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const linkInput = useRef<HTMLInputElement>(null);

  const load = useCallback(async (refresh = false) => {
    refresh ? setRefreshing(true) : setInitialBusy(true);
    setError("");
    try {
      const result = await api<Submission>(`submissions/${encodeURIComponent(token)}/`);
      dataRef.current = result;
      setData(result);
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 404) {
        dataRef.current = null;
        setData(null);
        setError("접수 내역을 찾을 수 없어요. 저장한 링크를 확인해주세요.");
      } else {
        setError(refresh && dataRef.current ? "최신 상태를 확인하지 못했어요. 잠시 후 다시 시도해주세요." : "연결하지 못했어요. 잠시 후 다시 시도해주세요.");
      }
    } finally {
      refresh ? setRefreshing(false) : setInitialBusy(false);
    }
  }, [token]);

  useEffect(() => {
    setReceiptUrl(`${window.location.origin}/s/${encodeURIComponent(token)}`);
    void load();
    void getMe().then(me => setAuthenticated(Boolean(me.authenticated && me.status === "ACTIVE"))).catch(() => undefined);
    return () => { if (copyTimer.current) clearTimeout(copyTimer.current); };
  }, [load, token]);

  async function copy() {
    try {
      await navigator.clipboard.writeText(receiptUrl);
      setCopied(true);
      setCopyError("");
      if (copyTimer.current) clearTimeout(copyTimer.current);
      copyTimer.current = setTimeout(() => setCopied(false), 2000);
    } catch {
      setCopied(false);
      setCopyError("링크를 선택해 직접 복사해주세요.");
      linkInput.current?.focus();
      linkInput.current?.select();
    }
  }

  async function claim() {
    setClaimStatus("");
    try {
      const result = await api<{ status: string }>("account/ownership-claims/", { method: "POST", body: { receipt_token: token } });
      setClaimStatus(result.status === "pending" ? "접수 관리 권한을 확인하고 있어요. 운영팀 안내를 기다려주세요." : "신청 상태를 확인했어요.");
    } catch (caught) {
      setClaimStatus(caught instanceof Error ? caught.message : "관리 신청을 처리하지 못했어요.");
    }
  }

  const knownStatus = data ? statuses[data.status] : null;
  const displayStatus = knownStatus ?? { label: "상태 확인 필요", description: "상태를 확인하지 못했어요. 다시 확인해주세요." };
  const statusClass = knownStatus ? `status-${data?.status}` : "status-unknown";

  return <>
    <div className="receipt-heading">{data && <div className="receipt-mark"><Check aria-hidden="true" /></div>}<h1 className="page-title">{data ? "첫 연결을 위한 준비가 시작됐어요." : "접수 확인"}</h1>
    {data && <p className="page-intro">제품을 접수했어요. 이 페이지에서 검토 상태를 확인하세요.</p>}</div>
    {data && knownStatus && <ol className="receipt-progress" aria-label="제품 검토 진행 단계">
      <li className="reached">접수 완료</li><li className={data.status !== "pending" ? "reached" : ""}>제품 검토</li><li className={data.status === "selected" || data.status === "declined" ? "reached" : ""}>{data.status === "declined" ? "이번 선정 보류" : "선정 및 연결"}</li>
    </ol>}
    {!data && initialBusy && <p className="loading-message" role="status">접수 정보를 불러오는 중…</p>}
    {!data && error && <div className="notice" role="alert"><p>{error}</p><button className="text-link" type="button" onClick={() => void load()}>다시 확인</button></div>}
    {data && <section className="receipt-panel" aria-label="접수한 제품 정보">
      <h2>접수 정보</h2>
      <dl>
        <div><dt>제품 주소</dt><dd className="receipt-url">{data.url}</dd></div>
        <div><dt>현재 상태</dt><dd><span className={`status ${statusClass}`}>{data.status === "selected" && <Check aria-hidden="true" />}{displayStatus.label}</span></dd></div>
        <div><dt>상태 설명</dt><dd>{displayStatus.description}</dd></div>
        {data.public_note && <div><dt>운영팀 안내</dt><dd className="operator-note">{data.public_note}</dd></div>}
      </dl>
      <div className="private-link">
        <h3>카카오 계정에서 관리하기</h3>
        <p>기존 링크 조회는 한시적으로 제공돼요. 로그인만으로 자동 귀속되지 않으며 운영팀이 관리 권한을 확인합니다.</p>
        <div className="copy-row"><input ref={linkInput} aria-label="비공개 확인 링크" value={receiptUrl} readOnly onFocus={event => event.currentTarget.select()} /><button className="button secondary" type="button" onClick={copy}>{copied ? <Check aria-hidden="true" /> : <Copy aria-hidden="true" />}{copied ? "복사했어요." : "링크 복사"}</button></div>
        <p role="status" className="copy-status">{copied ? "복사했어요." : copyError}</p>
        {authenticated ? <button className="button secondary claim-button" type="button" onClick={claim}>내 계정으로 관리 신청</button> : <Link className="button secondary claim-button" href="/login">카카오 로그인 후 관리 신청</Link>}
        {claimStatus && <p className="copy-status" role="status">{claimStatus}</p>}
      </div>
    </section>}
    {data && <div className="receipt-actions"><Link className="text-link" href="/">처음으로</Link><button className="text-link" type="button" disabled={refreshing} onClick={() => void load(true)}><RefreshCw aria-hidden="true" className={refreshing ? "spin" : ""} />{refreshing ? "확인 중…" : "상태 다시 확인"}</button></div>}
    {data && error && <p className="error refresh-error" role="alert">{error}</p>}
  </>;
}
