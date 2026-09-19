"use client";

import { useState } from "react";
import { matchingApi } from "@/lib/matching-api";
import { ConfirmDialog } from "./ui";
import { OAuthForm } from "./youtube-connect";

const GATE_STEPS = ["YouTube 채널을 연결합니다", "연결이 확인되면 콘솔이 열립니다", "캠페인 지원과 조건 협의를 시작합니다"];
const RECONNECT_STEPS = ["이전 채널 연결이 끊겼습니다", "YouTube 채널을 다시 연결합니다", "연결이 확인되면 콘솔이 다시 열립니다"];

/** 로그인만 한 인플루언서를 YouTube 인증으로 유도하는 전일 퍼널. 콘솔 내비게이션 없이 단독으로 그린다. */
export function CreatorVerificationGate({ csrf, configured, reconnectOnly, busy, onLogout }: { csrf: string; configured: boolean; reconnectOnly: boolean; busy: boolean; onLogout: () => void }) {
  const [leaving, setLeaving] = useState(false);
  const [withdrawing, setWithdrawing] = useState(false);
  const [error, setError] = useState("");

  async function withdraw() {
    setWithdrawing(true); setError("");
    try { await matchingApi("account/withdraw/", csrf, { confirm: true }); window.location.assign("/"); }
    catch (err) { setError((err as Error).message); }
    finally { setWithdrawing(false); }
  }

  return <section className="role-entry role-entry--creator">
    <div className="role-entry-message">
      <h1><span>{reconnectOnly ? "채널 연결이 끊겼습니다" : "콘솔을 열려면"}</span><span><span className="role-entry-highlight">{reconnectOnly ? "채널을 다시" : "YouTube 채널을"}</span></span><span>{reconnectOnly ? "연결해 주세요." : "연결해 주세요."}</span></h1>
      <p className="role-entry-description">{reconnectOnly ? "연결이 끊긴 동안에는 콘솔을 사용할 수 없습니다. 다시 연결하면 이어서 협업할 수 있습니다." : "인증된 인플루언서만 콘솔을 사용할 수 있습니다. 채널 연결은 1분이면 끝납니다."}</p>
    </div>
    <div className="role-entry-login"><div className="role-entry-panel">
      <h2 className="role-entry-panel-title">이렇게 진행됩니다</h2>
      <ol className="role-entry-steps">{(reconnectOnly ? RECONNECT_STEPS : GATE_STEPS).map(step => <li key={step}>{step}</li>)}</ol>
      {error ? <div role="alert" className="notice">{error}</div> : null}
      <OAuthForm csrf={csrf} configured={configured} label={reconnectOnly ? "YouTube 채널 다시 연결" : "YouTube 채널 연결"} />
      <div className="form-actions">
        <button type="button" className="button quiet" disabled={busy} onClick={onLogout}>로그아웃</button>
        <button type="button" className="button quiet" disabled={withdrawing} onClick={() => setLeaving(true)}>탈퇴하기</button>
      </div>
      <ConfirmDialog open={leaving} danger busy={withdrawing} title="탈퇴할까요?" description="탈퇴는 즉시 확정됩니다. 연락처·알림·연결 정보는 바로 삭제되고, 캠페인·거래 기록은 5년간 보관됩니다." confirmLabel="탈퇴하기" onCancel={() => setLeaving(false)} onConfirm={() => { setLeaving(false); void withdraw(); }} />
    </div></div>
  </section>;
}
