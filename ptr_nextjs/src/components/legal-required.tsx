"use client";

import { useState, type FormEvent } from "react";
import { missingSignupDocuments, signupAcceptances, type LegalState } from "@/lib/legal";
import { matchingApi } from "@/lib/matching-api";
import { LegalSignup } from "./legal-signup";

/** 가입 화면과 기존 계정의 누락·변경 문서 확인이 같은 항목을 사용한다. */
export function RequiredLegalForm({
  csrf,
  state,
  onChanged,
  disabled = false,
}: {
  csrf: string;
  state: LegalState;
  onChanged: (state: LegalState) => void | Promise<void>;
  disabled?: boolean;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const documents = missingSignupDocuments(state.required);
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy || disabled || !documents.length) return;
    const fields = new FormData(event.currentTarget);
    if (documents.some((key) => !fields.has(key === "age" ? "age_confirmed" : "terms_accepted")))
      return;
    setBusy(true);
    setError("");
    try {
      const result = await matchingApi<LegalState>("account/legal-acceptances/", csrf, {
        documents: signupAcceptances(documents),
      });
      await onChanged(result);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <form
      className="matching-form enrollment-form legal-required-form"
      onSubmit={submit}
      aria-busy={busy || disabled}
    >
      <p className="small-muted">
        현재 확인이 필요한 항목만 표시합니다. 채널 연결과 기업별 정보 전달은 해당 기능에서 별도로
        확인합니다.
      </p>
      <fieldset className="legal-required-fields" disabled={busy || disabled}>
        <LegalSignup documents={documents} />
      </fieldset>
      {error ? (
        <p className="notice" role="alert">
          {error}
        </p>
      ) : null}
      <button
        className="button primary"
        type="submit"
        disabled={busy || disabled || !documents.length}
      >
        {busy || disabled ? "저장 중…" : "확인하고 계속하기"}
      </button>
    </form>
  );
}
