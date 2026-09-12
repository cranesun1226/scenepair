"use client";

import Link from "next/link";
import { ArrowUpRight, RefreshCw, Sparkles } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { api, ApiError } from "@/lib/api";
import { getMe, type AuthMe } from "@/lib/auth";
import type { ProductList } from "@/lib/products";
import { getPublicConfig } from "@/lib/config";
import { SeedPreparationList } from "./seed/seed-preparation-list";

export function AdvertiserDashboard() {
  const router = useRouter();
  const [me, setMe] = useState<AuthMe | null>(null);
  const [error, setError] = useState("");
  const load = useCallback(async () => {
    setError("");
    try {
      const result = await getMe();
      if (!result.authenticated) { router.replace("/login?return_to=/advertiser"); return; }
      if (result.status !== "ACTIVE" || !result.required_consents_current) { router.replace(result.next_path ?? "/account/restricted"); return; }
      setMe(result);
    } catch { setError("내 광고를 불러오지 못했어요. 연결을 확인하고 다시 시도해주세요."); }
  }, [router]);
  useEffect(() => { void load(); }, [load]);

  if (error) return <div className="seed-load-error" role="alert"><p>{error}</p><button className="button secondary" onClick={() => void load()}><RefreshCw aria-hidden="true" /> 다시 시도</button></div>;
  if (!me) return <p role="status">내 광고를 불러오는 중…</p>;
  const seedEnabled = Boolean(me.advertiser_account?.seed_preparation_enabled);
  return <>
    {seedEnabled && <SeedPreparationList billingEnabled={Boolean(me.advertiser_account?.seed_billing_enabled)} />}
    <RegisteredProducts secondary={seedEnabled} />
  </>;
}

function RegisteredProducts({ secondary }: { secondary: boolean }) {
  const router = useRouter();
  const [data, setData] = useState<ProductList | null>(null);
  const [error, setError] = useState("");
  const [creativeEnabled, setCreativeEnabled] = useState(false);
  const load = useCallback(async () => {
    setError("");
    try { setData(await api<ProductList>("advertiser/products/")); }
    catch (caught) {
      if (caught instanceof ApiError && [401, 403].includes(caught.status)) router.replace(caught.code === "CONSENT_REQUIRED" ? "/consents" : "/login?return_to=/advertiser");
      else setError(caught instanceof Error ? caught.message : "제품을 불러오지 못했어요.");
    }
  }, [router]);
  useEffect(() => { void load(); }, [load]);
  useEffect(() => {
    if (!secondary) void getPublicConfig().then(config => setCreativeEnabled(config.ai_creative_enabled)).catch(() => undefined);
  }, [secondary]);

  if (secondary && !error && !data?.count) return null;
  const content = <>
    {error && <div className="notice" role="alert"><p>{error}</p><button className="text-link" onClick={() => void load()}>다시 시도</button></div>}
    {!data && !error && <p role="status">등록한 제품을 불러오는 중…</p>}
    {data?.count === 0 && <section className="account-empty"><h2>첫 제품의 광고를 준비하세요</h2><p>공개된 제품 주소를 등록하면 운영팀이 검토합니다.<br />등록한 제품의 상태와 다음 할 일을 이곳에서 확인할 수 있어요.</p><Link className="button" href="/advertiser/products/new">제품 등록하기</Link></section>}
    {data && data.count > 0 && <div className="product-table" role="table" aria-label="등록 제품"><div className="product-table-head" role="row"><span role="columnheader">제품 정보</span><span role="columnheader">상태</span><span role="columnheader">제출일</span><span role="columnheader">다음 할 일</span></div>{data.results.map(product => <div key={product.id} className="product-table-row" role="row"><span role="cell"><Link className="product-name-link" href={`/advertiser/products/${product.id}`}><strong>{product.name || product.url}</strong>{product.name && <small>{product.url}</small>}</Link>{product.public_note && <small>{product.public_note}</small>}</span><span role="cell"><span className={`status status-${product.status}`}>{product.status_label}</span></span><time role="cell" dateTime={product.created_at}>{new Intl.DateTimeFormat("ko-KR", { dateStyle: "medium" }).format(new Date(product.created_at))}</time><span role="cell"><Link className="text-link compact" href={product.latest_experiment?.has_meta_binding ? `/advertiser/experiments/${product.latest_experiment.id}` : `/advertiser/products/${product.id}`}>{product.latest_experiment?.has_meta_binding ? "성과 보기" : "제품 확인"}<ArrowUpRight aria-hidden="true" /></Link></span></div>)}</div>}
  </>;
  if (secondary) return <details className="legacy-products"><summary>이전에 등록한 제품 {data?.count ? `· ${data.count}개` : ""}</summary><p>기존 제품의 검토 결과와 연결된 광고 성과를 확인할 수 있어요.</p>{content}</details>;
  return <>
    <div className="account-heading"><div><h1>내 광고</h1><p>제품의 검토 상태와 다음 할 일을 확인하세요.</p></div>{Boolean(data?.count) && <Link className="button" href="/advertiser/products/new">새 제품 등록 <ArrowUpRight aria-hidden="true" /></Link>}</div>
    {content}
    {creativeEnabled && <Link className="text-link legacy-creative-link" href="/advertiser/creatives/new"><Sparkles aria-hidden="true" /> AI 광고 초안 만들기</Link>}
  </>;
}
