"use client";

import { useId, useRef, useState } from "react";
import { legalContent } from "@/lib/legal";

const ERRORS: Record<string, string> = {
  BETA_CSRF_REQUIRED:
    "신청 세션을 확인하지 못했어요. 브라우저의 쿠키 설정을 확인하고 다시 신청해 주세요.",
  BETA_INVALID_EMAIL: "이메일 주소를 확인해 주세요.",
  BETA_CONSENT_REQUIRED: "개인정보 수집·이용에 동의한 뒤 다시 신청해 주세요.",
  BETA_RATE_LIMITED: "신청 요청이 많아요. 1시간 후 다시 시도해 주세요.",
  NOT_FOUND: "지금은 알림 신청을 받고 있지 않아요.",
};

export function BetaInterest() {
  const id = useId();
  const pending = useRef(false);
  const [email, setEmail] = useState("");
  const [consent, setConsent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const [error, setError] = useState("");

  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending.current || !consent) return;
    pending.current = true;
    setBusy(true);
    setError("");
    try {
      // Fetch a fresh host-scoped token for each attempt, including after cookie expiration.
      const setup = await fetch("/api/beta/interest/", {
        cache: "no-store",
        credentials: "same-origin",
        signal: AbortSignal.timeout(15000),
      });
      const token = await setup.json();
      if (!setup.ok) throw new Error(token.error || "UNAVAILABLE");
      const response = await fetch("/api/beta/interest/", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json", "X-CSRFToken": token.csrf_token },
        body: JSON.stringify({
          email: email.trim(),
          consent,
          consent_version: token.consent_version,
        }),
        signal: AbortSignal.timeout(15000),
      });
      const result = await response.json();
      if (!response.ok || result.ok !== true) throw new Error(result.error || "UNAVAILABLE");
      setEmail("");
      setDone(true);
    } catch (cause) {
      setError(
        ERRORS[(cause as Error).message] ||
          "신청 완료를 확인하지 못했어요. 잠시 후 다시 시도해 주세요. 다시 신청해도 중복 저장되지 않아요.",
      );
    } finally {
      pending.current = false;
      setBusy(false);
    }
  }

  return (
    <div className="beta-interest">
      {done ? (
        <div className="beta-success" role="status" tabIndex={-1}>
          <strong>알림 신청이 완료됐어요</strong>
          <p>서비스가 준비되면 등록한 이메일로 안내할게요. 같은 주소는 한 번만 등록돼요.</p>
          <p className="small-muted">이메일을 잘못 입력했다면 올바른 주소로 다시 신청해 주세요.</p>
          <button
            className="button quiet"
            type="button"
            onClick={() => {
              setDone(false);
              setConsent(false);
            }}
          >
            다른 이메일 등록
          </button>
        </div>
      ) : (
        <form onSubmit={submit} aria-label="출시 알림 신청" aria-busy={busy}>
          <label htmlFor={`${id}-email`}>알림 받을 이메일</label>
          <div className="beta-email-row">
            <input
              id={`${id}-email`}
              name="email"
              type="email"
              autoComplete="email"
              inputMode="email"
              maxLength={254}
              required
              placeholder="you@example.com"
              value={email}
              disabled={busy}
              onChange={(event) => setEmail(event.target.value)}
              aria-describedby={`${id}-privacy${error ? ` ${id}-error` : ""}`}
            />
            <button type="submit" className="button primary" disabled={busy || !consent}>
              {busy ? "신청 중…" : "출시 알림 받기"}
            </button>
          </div>
          <p className="beta-consent-detail" id={`${id}-privacy`}>
            포투런이 서비스 출시·기능 오픈 안내를 위해 이메일을 수집·이용하며, 신청일로부터 1년간
            보관한 뒤 삭제합니다. 동의를 거부해도 둘러보기는 이용할 수 있어요. 철회·삭제 요청은{" "}
            <a href={`mailto:${legalContent.operator.email}`}>{legalContent.operator.email}</a>로
            보내 주세요.{" "}
            <a href="/privacy" target="_blank" rel="noopener noreferrer">
              개인정보처리방침
            </a>
          </p>
          <label className="beta-consent">
            <input
              type="checkbox"
              required
              checked={consent}
              disabled={busy}
              onChange={(event) => setConsent(event.target.checked)}
            />
            <span>[알림 신청 필수] 위 개인정보 수집·이용에 동의합니다.</span>
          </label>
          {error ? (
            <p className="notice" role="alert" id={`${id}-error`}>
              {error}
            </p>
          ) : null}
        </form>
      )}
    </div>
  );
}
