"use client";

import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import { ArrowLeft } from "lucide-react";
import { api, ApiError } from "@/lib/api";

type Preview = { product_count: number; running_experiment_count: number; can_withdraw: boolean; blockers: string[]; requires_ad_stop: boolean; retention_notice_version: string };
const reauthKey = "porturun:withdraw-reauth:v1";

export function WithdrawalPanel() {
  const router = useRouter(); const [preview, setPreview] = useState<Preview | null>(null); const [confirmed, setConfirmed] = useState(false); const [reauthReady, setReauthReady] = useState(false); const [requestKey] = useState(() => crypto.randomUUID()); const [busy, setBusy] = useState(false); const [error, setError] = useState(""); const [loading, setLoading] = useState(true); const [loadError, setLoadError] = useState<{ message: string; status: number } | null>(null);
  const loadPreview = useCallback(async () => {
    setLoading(true);
    setLoadError(null);
    try {
      setPreview(await api<Preview>("account/withdrawal-preview/"));
    } catch (caught) {
      setPreview(null);
      setLoadError({
        message: caught instanceof Error ? caught.message : "탈퇴 정보를 불러오지 못했어요.",
        status: caught instanceof ApiError ? caught.status : 0,
      });
    } finally {
      setLoading(false);
    }
  }, []);
  useEffect(() => { setReauthReady(sessionStorage.getItem(reauthKey) === "started"); void loadPreview(); }, [loadPreview]);
  async function proceed() { if (!confirmed || !preview) return; setBusy(true); setError(""); if (!reauthReady) { try { const result = await api<{ authorization_url: string }>("auth/kakao/start/", { method: "POST", body: { intent: "withdraw", return_to: "/account" } }); sessionStorage.setItem(reauthKey, "started"); window.location.assign(result.authorization_url); return; } catch (caught) { setError(caught instanceof Error ? caught.message : "본인 확인을 시작하지 못했어요."); setBusy(false); return; } } try { await api<{ status: string }>("account/withdraw/", { method: "POST", body: { confirm: true, retention_notice_version: preview.retention_notice_version }, headers: { "Idempotency-Key": requestKey } }); sessionStorage.removeItem(reauthKey); router.replace("/account/withdrawn"); } catch (caught) { if (caught instanceof ApiError && caught.code === "REAUTH_REQUIRED") { sessionStorage.removeItem(reauthKey); setReauthReady(false); setError("본인 확인 시간이 지났어요. 카카오 인증을 다시 진행해주세요."); } else setError(caught instanceof Error ? caught.message : "탈퇴를 요청하지 못했어요."); setBusy(false); } }
  return <><Link className="seed-back" href="/account"><ArrowLeft aria-hidden="true" /> 계정 설정으로 돌아가기</Link><div className="account-heading"><div><h1>계정 탈퇴</h1><p>삭제되는 정보와 진행 중인 광고를 먼저 확인해주세요.</p></div></div>{loading ? <p className="withdrawal-state loading-message" role="status">탈퇴 정보를 불러오는 중…</p> : loadError ? <section className="withdrawal-load-error" aria-labelledby="withdrawal-error-title"><h2 id="withdrawal-error-title">탈퇴 정보를 불러오지 못했어요</h2><p className="error" role="alert">{loadError.message}</p><button className="button secondary" type="button" onClick={loadError.status === 401 ? () => router.replace("/login") : loadPreview}>{loadError.status === 401 ? "카카오로 다시 로그인" : "다시 시도"}</button></section> : preview ? <section className="withdrawal-summary"><dl><div><dt>소유 제품</dt><dd>{preview.product_count}개</dd></div><div><dt>진행 중인 광고</dt><dd>{preview.running_experiment_count}개</dd></div></dl>{preview.requires_ad_stop && <div className="notice" role="status"><strong>진행 중인 광고가 있어요</strong><p>탈퇴는 바로 접수되고 포투런의 노출과 수집은 중지돼요. 외부 광고 매체의 집행 중지는 운영팀이 별도로 확인합니다.</p></div>}<div className="notice"><strong>탈퇴하면</strong><p>계정과 제품은 즉시 비공개 처리되고 개인정보는 기본 24시간 안에 정리됩니다. 이전 제품은 다시 가입해도 복구되지 않아요.</p></div><label className="check-row withdrawal-check"><input type="checkbox" checked={confirmed} onChange={event => setConfirmed(event.target.checked)} /><span>탈퇴를 진행하며 안내 내용을 확인했습니다</span></label>{error && <p className="error" role="alert">{error}</p>}<button className="button account-submit" type="button" onClick={proceed} disabled={!confirmed || busy}>{busy ? "처리 중…" : reauthReady ? "계정 탈퇴 확정" : "카카오로 본인 확인 후 탈퇴"}</button></section> : null}</>;
}
