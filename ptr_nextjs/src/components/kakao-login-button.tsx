"use client";

import { useState } from "react";
import { LoaderCircle } from "lucide-react";
import { api } from "@/lib/api";

export function KakaoLoginButton({ intent = "login", returnTo = "/advertiser", label = "카카오 로그인" }: { intent?: "login" | "switch" | "withdraw" | "reconnect"; returnTo?: string; label?: string }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function start() {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      const result = await api<{ authorization_url: string }>("auth/kakao/start/", { method: "POST", body: { intent, return_to: returnTo } });
      window.location.assign(result.authorization_url);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "로그인을 시작하지 못했어요.");
      setBusy(false);
    }
  }

  return <>
    <button className="kakao-button" type="button" onClick={start} disabled={busy}>
      {busy ? <LoaderCircle className="spin" aria-hidden="true" /> : <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3C6.48 3 2 6.58 2 11c0 2.84 1.85 5.33 4.63 6.75L5.45 22l4.72-2.68c.6.08 1.21.12 1.83.12 5.52 0 10-3.58 10-8.22S17.52 3 12 3Z" /></svg>}
      {busy ? "카카오로 이동 중…" : label}
    </button>
    {error && <p className="error auth-error" role="alert">{error}</p>}
  </>;
}
