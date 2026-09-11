"use client";

import Link from "next/link";
import { ArrowUpRight, Leaf, Sparkles } from "lucide-react";
import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { api, ApiError } from "@/lib/api";
import { getMe } from "@/lib/auth";
import { ProductList } from "@/lib/products";
import { getPublicConfig } from "@/lib/config";

export function AdvertiserDashboard() {
  const router = useRouter();
  const [data, setData] = useState<ProductList | null>(null);
  const [error, setError] = useState("");
  const [creativeEnabled, setCreativeEnabled] = useState(false);
  const [seedEnabled, setSeedEnabled] = useState(false);
  useEffect(() => { void api<ProductList>("advertiser/products/").then(setData).catch(caught => { if (caught instanceof ApiError && [401, 403].includes(caught.status)) router.replace(caught.code === "CONSENT_REQUIRED" ? "/consents" : "/login?return_to=/advertiser"); else setError(caught instanceof Error ? caught.message : "제품을 불러오지 못했어요."); }); }, [router]);
  useEffect(() => { void Promise.all([getPublicConfig(), getMe()]).then(([config, me]) => { setCreativeEnabled(config.ai_creative_enabled); setSeedEnabled(Boolean(me.advertiser_account?.seed_preparation_enabled)); }).catch(() => undefined); }, []);
  return <>
    <div className="account-heading"><div><h1>내 광고</h1><p>등록한 제품의 검토 상태를 확인하세요.</p></div><div className="account-heading-actions">{seedEnabled && <Link className="button" href="/advertiser/seed"><Leaf aria-hidden="true"/>Seed 광고 준비</Link>}{creativeEnabled && <Link className="button secondary" href="/advertiser/creatives/new"><Sparkles aria-hidden="true"/>기존 AI 초안</Link>}<Link className="button secondary" href="/advertiser/products/new">기존 제품 등록 <ArrowUpRight aria-hidden="true" /></Link></div></div>
    {seedEnabled && <section className="seed-dashboard-card"><div><span>새 준비 흐름</span><h2>제품 검토부터 승인 소재까지</h2><p>공개 URL로 시작해 운영팀 검토를 거친 Seed 광고 소재를 준비하세요. 지금은 결제하거나 집행하지 않습니다.</p></div><Link className="text-link" href="/advertiser/seed/new">Seed 광고 준비하기 <ArrowUpRight aria-hidden="true" /></Link></section>}
    {error && <div className="notice" role="alert">{error}</div>}
    {!data && !error && <p role="status">제품을 불러오는 중…</p>}
    {data?.count === 0 && <section className="account-empty"><h2>첫 제품을 등록해보세요.</h2><p>URL 하나로 접수하면 운영팀 검토 후 이 화면에서 결과를 알려드려요.</p><Link className="button" href="/advertiser/products/new">첫 제품 등록</Link></section>}
    {data && data.count > 0 && <div className="product-table" role="table" aria-label="등록 제품"><div className="product-table-head" role="row"><span role="columnheader">제품 정보</span><span role="columnheader">상태</span><span role="columnheader">제출일</span><span role="columnheader">성장 실험</span></div>{data.results.map(product => <div key={product.id} className="product-table-row" role="row"><span role="cell"><Link className="product-name-link" href={`/advertiser/products/${product.id}`}><strong>{product.name || product.url}</strong>{product.name && <small>{product.url}</small>}</Link>{product.public_note && <small>{product.public_note}</small>}</span><span role="cell"><span className={`status status-${product.status}`}>{product.status_label}</span></span><time role="cell" dateTime={product.created_at}>{new Intl.DateTimeFormat("ko-KR", { dateStyle: "medium" }).format(new Date(product.created_at))}</time><span role="cell">{product.latest_experiment ? <Link className="text-link compact" href={product.latest_experiment.has_meta_binding ? `/advertiser/experiments/${product.latest_experiment.id}` : `/advertiser/products/${product.id}`}>{product.latest_experiment.has_meta_binding ? "성과 보기" : "연결 준비"}<ArrowUpRight aria-hidden="true"/></Link> : <span className="muted">준비 전</span>}</span></div>)}</div>}
  </>;
}
