"use client";

import { FormEvent, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { api } from "@/lib/api";
import { allowedNextPath, getMe } from "@/lib/auth";

type Document = { id: string; key: string; version: string; title: string; body: string; effective_at: string };

export function ConsentRenewal() {
  const router = useRouter();
  const [documents, setDocuments] = useState<Document[]>([]);
  const [accepted, setAccepted] = useState<Record<string, boolean>>({});
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => { void Promise.all([getMe(), api<{ documents: Document[] }>("account/consent-documents/")]).then(([me, result]) => { if (!me.authenticated) router.replace("/login"); else if (me.required_consents_current) router.replace(allowedNextPath(me.next_path)); else setDocuments(result.documents); }).catch(() => setError("약관을 불러오지 못했어요.")); }, [router]);
  async function submit(event: FormEvent) { event.preventDefault(); if (documents.some(document => !accepted[document.key])) return setError("필수 항목에 동의해주세요."); setBusy(true); try { const result = await api<{ next_path: string }>("account/consents/", { method: "POST", body: { consents: documents.map(document => ({ key: document.key, version: document.version, accepted: true })) } }); router.replace(allowedNextPath(result.next_path)); } catch (caught) { setError(caught instanceof Error ? caught.message : "동의를 저장하지 못했어요."); setBusy(false); } }
  return <section className="auth-panel signup-panel"><h1>변경된 필수 내용을<br />확인해주세요.</h1><p>서비스를 계속 이용하려면 최신 내용을 확인하고 동의해주세요.</p><form className="account-form" onSubmit={submit}>{documents.map(document => <label key={document.id} className="check-row"><input type="checkbox" checked={Boolean(accepted[document.key])} onChange={event => setAccepted(current => ({ ...current, [document.key]: event.target.checked }))} /><span><strong>[필수]</strong> {document.title}</span></label>)}{error && <p className="error" role="alert">{error}</p>}<button className="button account-submit" disabled={busy}>동의하고 계속하기</button></form></section>;
}
