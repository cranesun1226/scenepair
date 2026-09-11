"use client";

import { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { api, ApiError } from "@/lib/api";
import { allowedNextPath } from "@/lib/auth";

export function ReconnectPanel() {
  const router = useRouter(); const [busy, setBusy] = useState(false); const [error, setError] = useState("");
  async function reconnect() { setBusy(true); setError(""); try { const result = await api<{ next_path: string }>("account/reconnect/", { method: "POST", body: { confirm: true } }); router.replace(allowedNextPath(result.next_path)); } catch (caught) { if (caught instanceof ApiError && ["REAUTH_REQUIRED", "AUTH_REQUIRED"].includes(caught.code)) { try { const result = await api<{ authorization_url: string }>("auth/kakao/start/", { method: "POST", body: { intent: "reconnect", return_to: "/account" } }); window.location.assign(result.authorization_url); return; } catch (startError) { setError(startError instanceof Error ? startError.message : "재인증을 시작하지 못했어요."); } } else setError(caught instanceof Error ? caught.message : "재연결하지 못했어요."); setBusy(false); } }
  return <section className="auth-panel"><h1>카카오 연결을<br />다시 확인해주세요.</h1><p>카카오 연결이 해제되어 본인 확인이 필요해요. 기존 계정에 연결된 같은 카카오로 진행해주세요.</p><button className="button account-submit reconnect-button" type="button" onClick={reconnect} disabled={busy}>{busy ? "확인 중…" : "이 계정으로 다시 연결하기"}</button>{error && <p className="error" role="alert">{error}</p>}<Link className="text-link" href="/account/withdraw">재연결하지 않고 탈퇴하기</Link></section>;
}
