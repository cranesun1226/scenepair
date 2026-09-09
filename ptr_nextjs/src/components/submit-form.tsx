"use client";

import { FormEvent, useEffect, useRef, useState } from "react";
import { ArrowUpRight, LoaderCircle } from "lucide-react";
import { useRouter } from "next/navigation";
import { getMe } from "@/lib/auth";
import { api } from "@/lib/api";
import { getPublicConfig } from "@/lib/config";

export function SubmitForm() {
  const router = useRouter();
  const [url, setUrl] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [accountEnabled, setAccountEnabled] = useState<boolean | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  useEffect(() => {
    void getPublicConfig().then(config => setAccountEnabled(config.advertiser_kakao_enabled)).catch(() => setAccountEnabled(true));
  }, []);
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
      const enabled = accountEnabled ?? (await getPublicConfig()).advertiser_kakao_enabled;
      if (!enabled) {
        const result = await api<{ receipt_token: string }>("submissions/", { url: normalized });
        router.push(`/s/${result.receipt_token}`);
        return;
      }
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
    <p className="small-text" id="submit-note">{accountEnabled === false ? "가입 없이 URL 하나로 시작하세요. 제출은 무료예요." : "제품 제출은 무료예요. 카카오로 가입 후 접수할 수 있어요."}</p>
  </div>;
}
