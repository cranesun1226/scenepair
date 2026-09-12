"use client";

import Link from "next/link";
import { FormEvent, useEffect, useRef, useState } from "react";
import { LoaderCircle } from "lucide-react";
import { useRouter } from "next/navigation";
import { allowedNextPath, getMe, notifyLogout } from "@/lib/auth";
import { api, ApiError } from "@/lib/api";

type ConsentDocument = { id: string; key: string; version: string; title: string; body: string };

export function SignupForm() {
  const router = useRouter();
  const nameRef = useRef<HTMLInputElement>(null);
  const [documents, setDocuments] = useState<ConsentDocument[]>([]);
  const [displayName, setDisplayName] = useState("");
  const [accepted, setAccepted] = useState<Record<string, boolean>>({});
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    setLoading(true); setError("");
    void Promise.all([getMe(), api<{ documents: ConsentDocument[] }>("account/consent-documents/")])
      .then(([me, result]) => {
        if (!me.authenticated) return router.replace("/login");
        if (me.status === "ACTIVE") return router.replace(allowedNextPath(me.next_path));
        if (me.status !== "PENDING_SIGNUP") return router.replace(me.next_path ?? "/account/restricted");
        setDocuments(result.documents);
        setLoading(false);
      }).catch(() => { setError("가입 정보를 불러오지 못했어요."); setLoading(false); });
  }, [router, retry]);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!displayName.trim()) { setError("표시 이름을 입력해주세요."); nameRef.current?.focus(); return; }
    if (!documents.length || documents.some(document => !accepted[document.key])) { setError("필수 항목에 동의해주세요."); return; }
    setBusy(true); setError("");
    try {
      const result = await api<{ next_path: string }>("account/signup/complete/", { method: "POST", body: { display_name: displayName, consents: documents.map(document => ({ key: document.key, version: document.version, accepted: true })) } });
      router.replace(allowedNextPath(result.next_path));
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "가입을 완료하지 못했어요.");
      setBusy(false);
    }
  }

  async function cancel() {
    setBusy(true); setError("");
    try {
      await api<void>("account/signup/", { method: "DELETE" });
      notifyLogout(); router.replace("/");
    } catch { setError("가입을 취소하지 못했어요. 다시 시도해주세요."); }
    finally { setBusy(false); }
  }

  if (loading) return <p role="status">가입 정보를 불러오는 중…</p>;
  if (!documents.length) return <div className="notice" role="alert"><p>{error || "필수 동의 내용을 불러오지 못했어요."}</p><button className="button secondary" onClick={() => setRetry(value => value + 1)}>다시 시도</button></div>;
  return <section className="auth-panel signup-panel" aria-labelledby="signup-title">
    <h1 id="signup-title">포투런에서 사용할<br />정보를 확인해주세요.</h1>
    <p>제품을 관리할 때 표시할 이름과 필수 항목만 확인해요.</p>
    <form className="account-form" onSubmit={submit} noValidate>
      <div className="field"><label htmlFor="display-name">표시 이름</label><input ref={nameRef} id="display-name" value={displayName} onChange={event => setDisplayName(event.target.value)} placeholder="예: 민수, 포투런 팀" maxLength={30} disabled={busy} /></div>
      <fieldset className="consent-list"><legend>필수 동의</legend>{documents.map(document => <div key={document.id} className="consent-row"><label className="consent-control"><input type="checkbox" checked={Boolean(accepted[document.key])} onChange={event => setAccepted(current => ({ ...current, [document.key]: event.target.checked }))} disabled={busy} /><span className="consent-copy"><strong>[필수]</strong> {document.title}에 동의합니다</span></label><Link href={document.key === "service_terms" ? "/terms" : "/legal/personal-data"} target="_blank">전문 보기<span className="sr-only">: {document.title}</span></Link></div>)}</fieldset>
      {error && <p className="error" role="alert">{error}</p>}
      <button className="button account-submit" disabled={busy}>{busy ? <>처리 중… <LoaderCircle className="spin" aria-hidden="true" /></> : "가입 완료하고 계속하기"}</button>
      <button type="button" className="text-link cancel-link" onClick={cancel} disabled={busy}>가입 취소</button>
    </form>
  </section>;
}
