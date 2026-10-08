"use client";

import { useEffect, useState } from "react";
import { matchingApi } from "@/lib/matching-api";
import type { LegalState } from "@/lib/legal";
import {
  needsSignupCompletion,
  signupCompletionUrl,
  signupReturnTarget,
} from "@/lib/signup-routing";
import { clearApiReads } from "@/lib/api-read";
import { SessionLoading } from "./app-shell";
import { EnrollmentLayout } from "./enrollment-layout";
import { RequiredLegalForm } from "./legal-required";
import { LoadingBlock } from "./ui";

type SignupSession = {
  user: { name: string } | null;
  csrf_token: string;
  legal_state?: LegalState | null;
};

export function SignupRedirect() {
  useEffect(() => {
    window.location.replace(signupCompletionUrl(window.location.pathname + window.location.search));
  }, []);
  return <SessionLoading label="가입 확인 화면으로 이동하고 있습니다…" />;
}

export function SignupCompletion({
  role,
  initialSession,
  next,
}: {
  role: "creator" | "business";
  initialSession?: SignupSession;
  next?: string;
}) {
  const [session, setSession] = useState(initialSession);
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  const [leaving, setLeaving] = useState(false);
  const endpoint = role === "business" ? "business/auth/me/" : "auth/me/";
  const target = signupReturnTarget(next);
  useEffect(() => {
    const controller = new AbortController();
    clearApiReads();
    void matchingApi<SignupSession>(endpoint, undefined, undefined, controller.signal)
      .then((me) => {
        if (controller.signal.aborted) return;
        if (!me.user) {
          window.location.replace("/");
          return;
        }
        if (!needsSignupCompletion(me)) {
          window.location.replace(target);
          return;
        }
        setSession(me);
        setError("");
      })
      .catch((e) => {
        if (!controller.signal.aborted) setError(e.message);
      });
    return () => controller.abort();
  }, [endpoint, target, retry]);
  async function logout() {
    if (!session || leaving) return;
    setLeaving(true);
    setError("");
    try {
      const result = await matchingApi<{ unstamp_url: string }>(
        role === "business" ? "business/auth/logout/" : "auth/logout/",
        session.csrf_token,
        {},
      );
      window.location.assign(result.unstamp_url);
    } catch (e) {
      setError((e as Error).message);
      setLeaving(false);
    }
  }
  return (
    <main id="main" className="console-entry">
      <div className="console-entry-body">
        <EnrollmentLayout
          role={role}
          step={0}
          accountCreated={role === "business"}
          headline={["거의 다 왔어요,", "약관만 확인해 주세요"]}
          lead="확인을 마치면 바로 이어서 시작해요."
        >
          <h1 id="signup-completion-title">가입 확인 마무리</h1>
          <p className="enrollment-description">
            필수 가입 확인을 마치면 {role === "business" ? "광고주" : "인플루언서"} 서비스를 이용할
            수 있어요.
          </p>
          {error ? (
            <p role="alert" className="notice">
              {error}
              <button
                type="button"
                className="inline-action"
                onClick={() => setRetry((value) => value + 1)}
              >
                다시 확인하기
              </button>
            </p>
          ) : null}
          {session?.user && session.legal_state?.required.length ? (
            <RequiredLegalForm
              csrf={session.csrf_token}
              state={session.legal_state}
              onChanged={(state) => {
                clearApiReads();
                setSession({ ...session, legal_state: state });
                if (!state.required.length) window.location.replace(target);
              }}
            />
          ) : error ? null : (
            <LoadingBlock label="가입 정보를 확인하고 있습니다…" />
          )}
          {session?.user ? (
            <button
              className="enrollment-link"
              type="button"
              disabled={leaving}
              onClick={() => void logout()}
            >
              로그아웃
            </button>
          ) : null}
          <p className="enrollment-legal">
            <a href="/terms">이용약관</a> · <a href="/privacy">개인정보처리방침·계정 문의</a>
          </p>
        </EnrollmentLayout>
      </div>
    </main>
  );
}
