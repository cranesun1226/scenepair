"use client";
import { useState } from "react";
import { safeExternalUrl } from "@/lib/external-links";
export function ExternalResourceLink({ url, label }: { url: string; label: string }) {
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState(false);
  const href = safeExternalUrl(url);
  if (!href) return <p className="small-muted">링크를 확인할 수 없습니다.</p>;
  return (
    <div className="resource-link">
      <a href={href} target="_blank" rel="noopener noreferrer" title={url}>
        {label} ↗<small>{new URL(href).hostname}</small>
      </a>
      <button
        type="button"
        className="button quiet"
        onClick={() => {
          void navigator.clipboard
            .writeText(href)
            .then(() => {
              setCopied(true);
              setError(false);
            })
            .catch(() => setError(true));
        }}
      >
        {copied ? "복사됨" : "링크 복사"}
      </button>
      {copied || error ? (
        <span className="sr-only" role="status">
          {error ? "복사하지 못했습니다. 링크를 길게 눌러 복사해 주세요." : "링크를 복사했습니다."}
        </span>
      ) : null}
    </div>
  );
}
