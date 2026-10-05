"use client";

import { useEffect, useState } from "react";

export function IdentityAvatar({
  src,
  name,
  company = false,
  className = "",
  variant = "normal",
}: {
  variant?: "normal" | "compact";
  className?: string;
  src?: string | null;
  name: string;
  company?: boolean;
}) {
  const [failed, setFailed] = useState(false);
  useEffect(() => setFailed(false), [src]);
  return (
    <span
      className={`identity-avatar identity-avatar--${variant} discovery-avatar${company ? " company" : ""} ${className}`}
      data-image-state={src && !failed ? "available" : "fallback"}
      aria-hidden="true"
    >
      {src && !failed ? (
        <img
          src={src}
          alt=""
          width={48}
          height={48}
          loading="lazy"
          decoding="async"
          onError={() => setFailed(true)}
        />
      ) : (
        <span className="identity-avatar-fallback">
          <span>{[...name.trim()].slice(0, 2).join("") || "P"}</span>
          {company ? <small>로고 없음</small> : null}
        </span>
      )}
    </span>
  );
}
