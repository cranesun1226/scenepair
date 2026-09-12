"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { Check, Copy, Link2, LineChart, Sparkles } from "lucide-react";
import { api } from "@/lib/api";
import { Product } from "@/lib/products";
import { ExperimentSummary, formatMoney } from "@/lib/meta-ads";
import { CreativeProject, creativeStatusLabel } from "@/lib/creatives";
import { getPublicConfig } from "@/lib/config";

export function ProductDetail({ id }: { id: string }) {
  const router = useRouter();
  const [product, setProduct] = useState<Product | null>(null); const [error, setError] = useState("");
  const [experiments, setExperiments] = useState<ExperimentSummary[] | null>(null);
  const [copied, setCopied] = useState<number | null>(null);
  const [creativeEnabled, setCreativeEnabled] = useState(false);
  const [creativeProjects, setCreativeProjects] = useState<CreativeProject[]>([]);
  useEffect(() => {
    void api<{ redirect_to: string }>(`advertiser/work-items/resolve/?kind=product&id=${encodeURIComponent(id)}`)
      .then(result => router.replace(result.redirect_to))
      .catch(() => void api<Product>(`advertiser/products/${encodeURIComponent(id)}/`).then(setProduct).catch(caught => setError(caught instanceof Error ? caught.message : "제품을 불러오지 못했어요.")));
  }, [id, router]);
  useEffect(() => { void api<{ results: ExperimentSummary[] }>(`advertiser/products/${encodeURIComponent(id)}/experiments/`).then(data => setExperiments(data.results)).catch(() => setExperiments([])); }, [id]);
  useEffect(() => { void getPublicConfig().then(config => { setCreativeEnabled(config.ai_creative_enabled); if (config.ai_creative_enabled) void api<{ results: CreativeProject[] }>(`advertiser/creative-projects/?product_id=${encodeURIComponent(id)}`).then(data => setCreativeProjects(data.results)).catch(() => setCreativeProjects([])); }).catch(() => undefined); }, [id]);
  async function copyLink(experiment: ExperimentSummary) { if (!experiment.meta_binding) return; await navigator.clipboard.writeText(experiment.meta_binding.tracking_url); setCopied(experiment.id); setTimeout(() => setCopied(null), 1800); }
  if (error) return <div className="notice" role="alert"><p>{error}</p><Link className="text-link" href="/advertiser">내 광고로 돌아가기</Link></div>;
  if (!product) return <p role="status">제품을 불러오는 중…</p>;
  return <><div className="account-heading"><div><h1>{product.name || "접수한 제품"}</h1><p>운영팀 검토 상태와 공개 안내를 확인하세요.</p></div><span className={`status status-${product.status}`}>{product.status_label}</span></div><section className="detail-list"><dl><div><dt>제품 주소</dt><dd><a href={product.url} rel="noreferrer" target="_blank">{product.url}</a></dd></div><div><dt>현재 상태</dt><dd>{product.status_label}</dd></div><div><dt>제출일</dt><dd>{new Intl.DateTimeFormat("ko-KR", { dateStyle: "long" }).format(new Date(product.created_at))}</dd></div><div><dt>운영팀 안내</dt><dd className="operator-note">{product.public_note || "운영팀의 검토를 기다리고 있어요."}</dd></div></dl></section>{creativeEnabled && <section className="product-creative-section"><div className="section-heading"><div><span className="creative-kicker"><Sparkles aria-hidden="true"/>AI CREATIVE</span><h2>AI 광고 소재</h2><p>이 제품을 바탕으로 Meta 광고 초안을 만들고 승인할 수 있어요.</p></div><Link className="button small" href={`/advertiser/creatives/new?product_id=${product.id}&url=${encodeURIComponent(product.url)}`}><Sparkles aria-hidden="true"/>새 초안 만들기</Link></div>{creativeProjects.length > 0 && <div className="product-creative-list">{creativeProjects.map(project => <Link key={project.id} href={`/advertiser/creatives/${project.id}`}><span><strong>{project.title || "AI 광고 소재"}</strong><small>{new Intl.DateTimeFormat("ko-KR", { dateStyle: "medium" }).format(new Date(project.updated_at))}</small></span><span className={`status status-${project.current_run?.status ?? "pending"}`}>{creativeStatusLabel(project.current_run?.status)}</span></Link>)}</div>}</section>}<section className="growth-experiments" aria-labelledby="growth-title"><div className="section-heading"><div><h2 id="growth-title">성장 실험</h2><p>운영팀이 준비한 실험과 Meta 성과 연결 상태를 확인하세요.</p></div><Link className="text-link" href="/advertiser/integrations/meta"><Link2 aria-hidden="true"/>Meta 연결 설정</Link></div>{experiments === null ? <p className="loading-message" role="status">성장 실험을 불러오는 중…</p> : experiments.length === 0 ? <div className="empty-experiments"><LineChart aria-hidden="true"/><h3>성장 실험을 준비하고 있어요</h3><p>선정 후 운영팀이 성장 실험을 준비해요.</p></div> : <div className="experiment-list">{experiments.map(experiment => <article key={experiment.id}><div><span className={`plain-status experiment-${experiment.status}`}>{experiment.status_label}</span><h3>{experiment.name}</h3><p>운영 예산 {formatMoney(experiment.budget)} · {experiment.channel === "meta" ? "Meta" : experiment.channel}</p>{experiment.public_summary && <p>{experiment.public_summary}</p>}</div><div className="experiment-actions">{experiment.meta_binding ? <><span className="binding-state"><Check aria-hidden="true"/>{experiment.meta_binding.measurement_status === "verified" ? "측정 확인됨" : "Meta 연결됨"} · {experiment.meta_binding.campaign_name}</span><button className="quiet-button" type="button" onClick={() => void copyLink(experiment)}>{copied === experiment.id ? <Check aria-hidden="true"/> : <Copy aria-hidden="true"/>}{copied === experiment.id ? "복사됨" : "실험 링크 복사"}</button><Link className="button small" href={`/advertiser/experiments/${experiment.id}`}>성과 보기</Link></> : <Link className="button small secondary" href={`/advertiser/integrations/meta?experiment_id=${experiment.id}`}><Link2 aria-hidden="true"/>Meta 캠페인 연결</Link>}</div></article>)}</div>}</section><Link className="text-link" href="/advertiser">내 광고로 돌아가기</Link></>;
}
