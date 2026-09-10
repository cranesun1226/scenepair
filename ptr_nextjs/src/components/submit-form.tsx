"use client";

import { FormEvent, useRef, useState } from "react";
import { ArrowUpRight, LoaderCircle } from "lucide-react";
import { useRouter } from "next/navigation";
import { getMe } from "@/lib/auth";

export function SubmitForm() {
  const router = useRouter();
  const [url, setUrl] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const inputRef = useRef<HTMLInputElement>(null);
  async function submit(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    const normalized = url.trim();
    if (!normalized) {
      setError("제품 주소를 입력해주세요.");
      inputRef.current?.focus();
      return;
    }
    setBusy(true); setError("");
    try {
      const draft = { url: normalized, createdAt: new Date().toISOString(), draftId: crypto.randomUUID() };
      try { sessionStorage.setItem("porturun:submission-draft:v1", JSON.stringify(draft)); }
      catch { setError("브라우저가 주소를 보관할 수 없어요. 로그인 후 다시 입력해주세요."); }
      const me = await getMe();
      router.push(me.authenticated && me.status === "ACTIVE" ? "/advertiser/products/new" : "/login?return_to=/advertiser/products/new");
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "요청을 처리하지 못했어요. 잠시 후 다시 시도해주세요.");
      inputRef.current?.focus();
      setBusy(false);
    }
  }
  return <div className="submit-area" id="submit">
    <form onSubmit={submit} className="submit-form" noValidate>
      <label htmlFor="product-url" className="sr-only">제품 주소</label>
      <div className="submit-row">
        <div className="submit-input">
          <input ref={inputRef} id="product-url" name="url" type="text" inputMode="url" autoComplete="url" placeholder="https://your-product.com" value={url} onChange={e => { setUrl(e.target.value); if (error) setError(""); }} maxLength={1000} aria-invalid={Boolean(error)} aria-describedby={error ? "submit-note submit-error" : "submit-note"} disabled={busy} />
          {error && <p className="error" id="submit-error" role="alert">{error}</p>}
        </div>
        <button className="button" disabled={busy}>{busy ? <>제출 중… <LoaderCircle className="spin" aria-hidden="true" /></> : <>제품 제출 <ArrowUpRight aria-hidden="true" /></>}</button>
      </div>
    </form>
    <p className="small-text" id="submit-note">제품 제출은 무료예요. 카카오로 가입 후 접수할 수 있어요.</p>
  </div>;
}
