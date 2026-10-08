"use client";
import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { needsSignupCompletion, signupCompletionUrl } from "@/lib/signup-routing";
import type { LegalState } from "@/lib/legal";

/** 서버 세션 조회가 실패한 경우만 복구한다. 소개 화면은 콘솔 코드를 가져오지 않는다. */
export function HomeSessionRecovery({ endpoint, target }: { endpoint: string; target: string }) {
  const router = useRouter();
  useEffect(() => {
    const controller = new AbortController();
    const timeout = window.setTimeout(() => controller.abort(), 5000);
    void fetch(`/api/${endpoint}`, {
      credentials: "same-origin",
      cache: "no-store",
      signal: controller.signal,
    })
      .then(async (response) =>
        response.ok
          ? (response.json() as Promise<{ user: unknown; legal_state?: LegalState }>)
          : null,
      )
      .then((session) => {
        if (!controller.signal.aborted && session?.user)
          router.replace(needsSignupCompletion(session) ? signupCompletionUrl(target) : target);
      })
      .catch(() => {})
      .finally(() => window.clearTimeout(timeout));
    return () => {
      controller.abort();
      window.clearTimeout(timeout);
    };
  }, [endpoint, target, router]);
  return null;
}
