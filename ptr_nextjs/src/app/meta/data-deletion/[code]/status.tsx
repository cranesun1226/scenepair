"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { CheckCircle2, Clock3 } from "lucide-react";
import { api } from "@/lib/api";

export function DeletionStatus({ code }: { code: string }) {
  const [status, setStatus] = useState<"pending" | "completed" | "failed" | "missing" | null>(null);
  useEffect(() => { void api<{ status: "pending" | "completed" | "failed" }>(`integrations/meta/data-deletion/${encodeURIComponent(code)}/`).then(data => setStatus(data.status)).catch(() => setStatus("missing")); }, [code]);
  return <section className="deletion-status">{status === "completed" ? <CheckCircle2 aria-hidden="true"/> : <Clock3 aria-hidden="true"/>}<h1>{status === "completed" ? "Meta 데이터 삭제가 완료됐어요" : status === "missing" ? "삭제 요청을 찾을 수 없어요" : status === "failed" ? "삭제 요청을 다시 확인하고 있어요" : "Meta 데이터 삭제를 처리하고 있어요"}</h1><p>이 화면에는 계정명이나 광고 성과 등 개인정보를 표시하지 않아요.</p><Link className="text-link" href="/">포투런 홈으로</Link></section>;
}
