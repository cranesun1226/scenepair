"use client";

import { useState } from "react";
import { matchingApi } from "@/lib/matching-api";
import { ConfirmDialog } from "./ui";

/** 인증 퍼널 하단의 최소 계정 탈출구. 양 역할 게이트가 공유한다. */
export function GateAccountActions({ csrf, busy, onLogout }: { csrf: string; busy: boolean; onLogout: () => void }) {
  const [leaving, setLeaving] = useState(false);
  const [withdrawing, setWithdrawing] = useState(false);
  const [error, setError] = useState("");

  async function withdraw() {
    setWithdrawing(true); setError("");
    try { await matchingApi("account/withdraw/", csrf, { confirm: true }); window.location.assign("/"); }
    catch (err) { setError((err as Error).message); }
    finally { setWithdrawing(false); }
  }

  return <div className="gate-account">
    {error ? <div role="alert" className="notice">{error}</div> : null}
    <div className="enrollment-secondary">
      <button type="button" className="enrollment-link" disabled={busy} onClick={onLogout}>로그아웃</button>
      <details className="gate-account-details"><summary>계정 관리</summary><button type="button" className="enrollment-link" disabled={busy || withdrawing} onClick={() => setLeaving(true)}>탈퇴하기</button></details>
    </div>
    <ConfirmDialog open={leaving} danger busy={withdrawing} title="탈퇴할까요?" description="탈퇴는 즉시 확정됩니다. 연락처·알림·연결 정보는 바로 삭제되고, 캠페인·거래 기록은 5년간 보관됩니다." confirmLabel="탈퇴하기" onCancel={() => setLeaving(false)} onConfirm={() => { setLeaving(false); void withdraw(); }} />
  </div>;
}
