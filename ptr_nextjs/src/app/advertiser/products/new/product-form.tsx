"use client";

import { FormEvent, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { LoaderCircle, Sparkles } from "lucide-react";
import { useRouter } from "next/navigation";
import { api, ApiError } from "@/lib/api";
import { Product } from "@/lib/products";
import { getPublicConfig } from "@/lib/config";
import { getMe } from "@/lib/auth";

const draftKey = "porturun:submission-draft:v1";
type Draft = { url: string; createdAt: string; draftId: string };

function readDraft(): Draft | null {
  try { const draft = JSON.parse(sessionStorage.getItem(draftKey) ?? "null") as Draft | null; if (!draft || Date.now() - new Date(draft.createdAt).getTime() > 86_400_000) { sessionStorage.removeItem(draftKey); return null; } return draft; } catch { return null; }
}

export function NewProductForm() {
  const router = useRouter();
  const inputRef = useRef<HTMLInputElement>(null);
  const [url, setUrl] = useState("");
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [creativeEnabled, setCreativeEnabled] = useState(false);
  const [routing, setRouting] = useState(true);
  useEffect(() => {
    const draft = readDraft(); setUrl(draft?.url ?? ""); setKey(draft?.draftId ?? crypto.randomUUID());
    void getMe().then(me => {
      if (!me.authenticated) { router.replace("/login?return_to=/advertiser/products/new"); return; }
      if (me.status !== "ACTIVE" || !me.required_consents_current) { router.replace(me.next_path ?? "/account/restricted"); return; }
      if (me.advertiser_account?.seed_preparation_enabled) { router.replace(`/advertiser/seed/new${draft?.url ? `?url=${encodeURIComponent(draft.url)}` : ""}`); return; }
      setRouting(false);
      void getPublicConfig().then(config => setCreativeEnabled(config.ai_creative_enabled)).catch(() => undefined);
    }).catch(() => { setError("계정 상태를 확인하지 못했어요. 새로고침 후 다시 시도해주세요."); setRouting(false); });
  }, [router]);
  async function submit(event: FormEvent) { event.preventDefault(); if (!url.trim()) { setError("제품 주소를 입력해주세요."); inputRef.current?.focus(); return; } setBusy(true); setError(""); try { const product = await api<Product>("submissions/", { method: "POST", body: { url: url.trim() }, headers: { "Idempotency-Key": key || crypto.randomUUID() } }); sessionStorage.removeItem(draftKey); router.replace(`/advertiser/products/${product.id}`); } catch (caught) { if (caught instanceof ApiError && caught.status === 401) router.replace("/login?return_to=/advertiser/products/new"); else { setError(caught instanceof Error ? caught.message : "제품을 제출하지 못했어요."); setBusy(false); inputRef.current?.focus(); } } }
  if (routing) return <p role="status">제품 등록 화면을 준비하는 중…</p>;
  return <><div className="account-heading"><div><h1>제품 등록</h1><p>제품 주소를 확인하고 직접 제출해주세요.</p></div></div><form className="account-form product-create-form" onSubmit={submit} noValidate><div className="field"><label htmlFor="new-product-url">제품 주소</label><input ref={inputRef} id="new-product-url" inputMode="url" autoComplete="url" value={url} onChange={event => setUrl(event.target.value)} placeholder="https://your-product.com" maxLength={1000} disabled={busy} aria-invalid={Boolean(error)} aria-describedby={error ? "product-url-error" : undefined} /><small>제출 후 운영팀이 검토해요. 광고 집행은 별도 안내 후 진행돼요.</small></div>{error && <p id="product-url-error" className="error" role="alert">{error}</p>}<button className="button account-submit" disabled={busy}>{busy ? <>제출 중… <LoaderCircle className="spin" aria-hidden="true" /></> : "제품 제출"}</button>{creativeEnabled && <div className="creative-product-divider"><span>또는</span></div>}{creativeEnabled && <Link className="button secondary account-submit" href={`/advertiser/creatives/new${url.trim() ? `?url=${encodeURIComponent(url.trim())}` : ""}`}><Sparkles aria-hidden="true"/>AI 광고 초안 만들기</Link>}</form></>;
}
