"use client";

import { useState, type FormEvent } from "react";
import { missingSignupDocuments, signupAcceptances, type LegalState } from "@/lib/legal";
import { matchingApi } from "@/lib/matching-api";
import { LegalSignup } from "./legal-signup";
import { Modal } from "./ui";

/** 가입 화면과 기존 계정의 누락·변경 문서 확인이 같은 항목을 사용한다. */
export function RequiredLegalForm({ csrf, state, onChanged }: { csrf: string; state: LegalState; onChanged: (state: LegalState) => void | Promise<void> }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const documents = missingSignupDocuments(state.required);
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy || !documents.length) return;
    const fields = new FormData(event.currentTarget);
    if (documents.some(key => !fields.has(key === "age" ? "age_confirmed" : "terms_accepted"))) return;
    setBusy(true); setError("");
    try {
      const result = await matchingApi<LegalState>("account/legal-acceptances/", csrf, { documents: signupAcceptances(documents) });
      await onChanged(result);
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }
  return <form className="matching-form enrollment-form legal-required-form" onSubmit={submit}>
    <p className="small-muted">현재 확인이 필요한 항목만 표시합니다. 채널 연결과 기업별 정보 전달은 해당 기능에서 별도로 확인합니다.</p>
    <fieldset className="legal-required-fields" disabled={busy}><LegalSignup documents={documents} /></fieldset>
    {error ? <p className="notice" role="alert">{error}</p> : null}
    <button className="button primary" type="submit" disabled={busy || !documents.length}>{busy ? "저장 중…" : "확인하고 계속하기"}</button>
  </form>;
}

/** 기존 읽기·대화 경로는 보존하고 기본 확인을 한 창으로 모은다. */
export function RequiredLegalNotice({ csrf, state, onChanged }: { csrf: string; state: LegalState; onChanged: () => void | Promise<void> }) {
  const [open, setOpen] = useState(false);
  if (!state.required.length) return null;
  return <>
    <div className="legal-required-notice"><span>가입 정보에 확인이 필요한 항목이 있어요.</span><button className="enrollment-link" type="button" onClick={() => setOpen(true)}>가입 확인 마무리</button></div>
    {open ? <Modal title="가입 확인" onClose={() => setOpen(false)}><RequiredLegalForm csrf={csrf} state={state} onChanged={async result => { await onChanged(); if (!result.required.length) setOpen(false); }} /></Modal> : null}
  </>;
}
