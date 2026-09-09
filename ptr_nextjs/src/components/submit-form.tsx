"use client";

import { FormEvent, useState } from "react";
import { ArrowUpRight, LoaderCircle } from "lucide-react";
import { useRouter } from "next/navigation";
import { api } from "@/lib/api";

export function SubmitForm() {
  const router = useRouter();
  const [url, setUrl] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function submit(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    setBusy(true); setError("");
    try {
      const result = await api<{ receipt_token: string }>("submissions/", { url });
      router.push(`/s/${result.receipt_token}`);
    } catch (error) {
      setError(error instanceof Error ? error.message : "제출하지 못했어요.");
      setBusy(false);
    }
  }
  return <div className="submit-area" id="submit">
    <form onSubmit={submit} className="submit-form" aria-label="제품 URL 제출">
      <label className="sr-only" htmlFor="product-url">공개 제품 URL</label>
      <input id="product-url" name="url" type="text" inputMode="url" autoComplete="url" placeholder="https://your-product.com" value={url} onChange={e => setUrl(e.target.value)} required maxLength={1000} aria-describedby="submit-note submit-error" disabled={busy} />
      <button className="button" disabled={busy}>{busy ? <>제출 중 <LoaderCircle className="spin" /></> : <>제품 제출하기 <ArrowUpRight /></>}</button>
    </form>
    <p className="small-text" id="submit-note">무료 제출 · 선정 제품에 한해 성장 실험 진행</p>
    <p className="error" id="submit-error" role="alert">{error}</p>
  </div>;
}
