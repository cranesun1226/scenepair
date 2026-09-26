"use client";

import { useEffect, useState } from "react";

export function IdentityAvatar({ src, name, company = false, className = "" }: { className?: string; src?: string | null; name: string; company?: boolean }) {
  const [failed, setFailed] = useState(false);
  useEffect(() => setFailed(false), [src]);
  return <span className={`identity-avatar discovery-avatar${company ? " company" : ""} ${className}`} aria-hidden="true">{src && !failed ? <img src={src} alt="" width={48} height={48} loading="lazy" decoding="async" onError={() => setFailed(true)} /> : <span>{[...name.trim()].slice(0, 2).join("") || "P"}</span>}</span>;
}
