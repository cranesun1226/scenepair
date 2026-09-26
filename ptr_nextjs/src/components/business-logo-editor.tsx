"use client";

import { useRef, useState } from "react";
import { matchingApi, type Business } from "@/lib/matching-api";
import { DiscoveryAvatar } from "./discovery-shared";

export function BusinessLogoEditor({ business, csrf, onChanged }: { business: Business; csrf: string; onChanged: () => Promise<void> }) {
  const input = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function update(file?: File) {
    if (busy) return;
    if (file && (file.size > 2 * 1024 * 1024 || !["image/png", "image/jpeg", "image/webp"].includes(file.type))) {
      setError("2MB 이하의 PNG·JPEG·WebP 로고를 선택해 주세요."); return;
    }
    setBusy(true); setError("");
    try {
      const data = new FormData();
      if (file) data.append("file", file);
      await matchingApi(file ? "business/profile/logo/" : "business/profile/logo/delete/", csrf, file ? data : {});
      await onChanged();
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); if (input.current) input.current.value = ""; }
  }
  return <div className="business-logo-editor" aria-label="기업 로고">
    <DiscoveryAvatar company name={business.name} src={business.logo_url} />
    <input ref={input} className="sr-only" type="file" accept="image/png,image/jpeg,image/webp" tabIndex={-1} aria-label="기업 로고 파일" onChange={event => { const file = event.target.files?.[0]; if (file) void update(file); }} />
    <button className="button quiet" type="button" disabled={busy} onClick={() => input.current?.click()}>{busy ? "처리 중…" : business.logo_url ? "로고 변경" : "로고 등록"}</button>
    {business.logo_url ? <button className="button quiet" type="button" disabled={busy} onClick={() => void update()}>로고 삭제</button> : null}
    <p>탐색 목록에 표시할 기업 로고 · PNG, JPEG, WebP · 최대 2MB</p>
    {error ? <p className="notice" role="alert">{error}</p> : null}
  </div>;
}
