"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";

const draftKey = "porturun:submission-draft:v1";
type Draft = { url: string; createdAt: string; draftId: string };

function savedUrl() {
  try {
    const draft = JSON.parse(sessionStorage.getItem(draftKey) ?? "null") as Draft | null;
    if (!draft || Date.now() - new Date(draft.createdAt).getTime() > 86_400_000) {
      sessionStorage.removeItem(draftKey);
      return "";
    }
    return draft.url;
  } catch { return ""; }
}

export function NewProductForm() {
  const router = useRouter();
  useEffect(() => {
    const url = savedUrl();
    router.replace(`/advertiser/seed/new${url ? `?url=${encodeURIComponent(url)}` : ""}`);
  }, [router]);
  return <p role="status">광고 만들기 화면으로 이동하는 중…</p>;
}
