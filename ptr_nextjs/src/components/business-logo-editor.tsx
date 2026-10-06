"use client";

import { useRef, useState } from "react";
import { matchingApi, type Business } from "@/lib/matching-api";
import { DiscoveryAvatar } from "./discovery-shared";

export function BusinessLogoEditor({
  business,
  csrf,
  onChanged,
}: {
  business: Business;
  csrf: string;
  onChanged: () => Promise<void>;
}) {
  const input = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [authority, setAuthority] = useState(false);
  async function update(file: File) {
    if (busy) return;
    if (!authority) {
      setError("기업 로고를 사용할 권한이 있는지 확인해 주세요.");
      return;
    }
    if (
      file.size === 0 ||
      file.size > 2 * 1024 * 1024 ||
      !["image/png", "image/jpeg", "image/webp"].includes(file.type)
    ) {
      setError("2MB 이하의 PNG·JPEG·WebP 로고를 선택해 주세요.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      const data = new FormData();
      data.append("file", file);
      data.append("payload", JSON.stringify({ logo_authority_confirmed: true }));
      await matchingApi("business/profile/logo/", csrf, data);
      await onChanged();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
      if (input.current) input.current.value = "";
    }
  }
  return (
    <div className="business-logo-editor" aria-label="기업 로고">
      <DiscoveryAvatar company name={business.name} src={business.logo_url} />
      <input
        ref={input}
        className="sr-only"
        type="file"
        accept="image/png,image/jpeg,image/webp"
        tabIndex={-1}
        aria-label="기업 로고 파일"
        onChange={(event) => {
          const file = event.target.files?.[0];
          if (file) void update(file);
        }}
      />
      <label className="consent">
        <input
          className="check"
          type="checkbox"
          checked={authority}
          disabled={busy}
          onChange={(event) => setAuthority(event.target.checked)}
        />
        <span>기업 로고를 표시할 권한이 있습니다.</span>
      </label>
      <button
        className="button quiet"
        type="button"
        disabled={busy || !authority}
        onClick={() => input.current?.click()}
      >
        {busy ? "처리 중…" : business.logo_url ? "로고 변경" : "로고 등록"}
      </button>
      <p className="field-hint">
        PNG, JPEG, WebP · 최대 2MB. 등록한 로고는 다른 로고로 변경할 수 있습니다.
      </p>
      {error ? (
        <p className="notice" role="alert">
          {error}
        </p>
      ) : null}
    </div>
  );
}
