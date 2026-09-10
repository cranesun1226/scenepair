"use client";

import Link from "next/link";
import { FormEvent, useEffect, useRef, useState } from "react";
import { ArrowRight, ImagePlus, LoaderCircle, Sparkles } from "lucide-react";
import { useRouter } from "next/navigation";
import { api, ApiError } from "@/lib/api";
import { CreativeProject, CreativeRun, mutationHeaders } from "@/lib/creatives";
import { getPublicConfig } from "@/lib/config";
import { uploadForm } from "@/lib/upload";

type Created = { project: CreativeProject; run: CreativeRun | null; redirect_to: string };

export function NewCreativeProject({ initialUrl, productId }: { initialUrl: string; productId: string }) {
  const router = useRouter();
  const fileRef = useRef<HTMLInputElement>(null);
  const [enabled, setEnabled] = useState<boolean | null>(null);
  const [url, setUrl] = useState(initialUrl);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [benefits, setBenefits] = useState("");
  const [audience, setAudience] = useState("");
  const [direction, setDirection] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [rights, setRights] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => { void getPublicConfig().then(config => setEnabled(config.ai_creative_enabled)).catch(() => setEnabled(false)); }, []);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!url.trim() && !name.trim() && !description.trim() && !benefits.trim()) {
      setError("제품 주소 또는 제품 정보를 한 가지 이상 입력해주세요.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      const hasUpload = Boolean(file);
      const created = await api<Created>("advertiser/creative-projects/", {
        method: "POST",
        headers: mutationHeaders(),
        body: {
          product_id: productId || undefined,
          url: url.trim(),
          manual_input: {
            product_name: name.trim(),
            description: description.trim(),
            benefits: benefits.split("\n").map(value => value.trim()).filter(Boolean).slice(0, 5),
            target_audience: audience.trim(),
            desired_direction: direction.trim(),
            locale: "ko-KR",
          },
          start: !hasUpload,
          rights_attested: rights,
          rights_notice_version: rights ? "creative-assets-2026-09.v1" : "",
        },
        timeout: 30_000,
      });
      if (file) {
        const form = new FormData();
        form.append("file", file);
        form.append("usage", rights ? "creative_allowed" : "analysis_only");
        form.append("rights_attested", String(rights));
        form.append("rights_notice_version", rights ? "creative-assets-2026-09.v1" : "");
        await uploadForm(`advertiser/creative-projects/${created.project.id}/assets/`, form, mutationHeaders());
        await api(`advertiser/creative-projects/${created.project.id}/runs/`, {
          method: "POST",
          headers: mutationHeaders(),
          body: { kind: "initial", expected_input_version: created.project.input_version + 1 },
        });
      }
      router.replace(created.redirect_to);
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) {
        router.replace("/login?return_to=/advertiser/creatives/new");
        return;
      }
      setError(caught instanceof Error ? caught.message : "AI 광고 소재 생성을 시작하지 못했어요.");
      setBusy(false);
    }
  }

  if (enabled === null) return <p className="loading-message" role="status">AI 광고 소재 화면을 준비하는 중…</p>;
  if (!enabled) return <div className="notice creative-disabled"><h1>AI 광고 소재를 준비하고 있어요</h1><p>현재 제한된 광고주를 대상으로 검증 중입니다.</p><Link className="text-link" href="/advertiser">내 광고로 돌아가기</Link></div>;

  return <>
    <div className="creative-breadcrumb"><Link href="/advertiser">내 광고</Link><span aria-hidden="true">/</span><span>AI 광고 소재</span></div>
    <div className="account-heading creative-heading"><div><span className="creative-kicker"><Sparkles aria-hidden="true"/>AI CREATIVE</span><h1>광고 초안 만들기</h1><p>제품 자료를 바탕으로 서로 다른 방향의 Meta 광고 소재 3개를 만듭니다.</p></div><span className="creative-step-badge">1 / 3 · 제품 입력</span></div>
    <ol className="creative-steps" aria-label="광고 소재 제작 단계"><li className="active"><b>1</b><span>제품 입력</span></li><li><b>2</b><span>초안 검토</span></li><li><b>3</b><span>Meta 등록</span></li></ol>
    <form className="creative-intake" onSubmit={submit} noValidate>
      <section><div className="section-heading"><div><h2>제품 자료</h2><p>공개된 제품 주소가 있으면 분석 정확도가 높아집니다.</p></div></div>
        <div className="field"><label htmlFor="creative-url">제품 주소 <span className="optional">선택</span></label><input id="creative-url" value={url} onChange={event => setUrl(event.target.value)} inputMode="url" autoComplete="url" placeholder="https://your-product.com" disabled={busy}/></div>
        <div className="creative-two-columns"><div className="field"><label htmlFor="creative-name">제품명 <span className="optional">선택</span></label><input id="creative-name" value={name} onChange={event => setName(event.target.value)} maxLength={120} placeholder="예: 포투런 데일리 키트" disabled={busy}/></div><div className="field"><label htmlFor="creative-audience">주요 고객 <span className="optional">선택</span></label><input id="creative-audience" value={audience} onChange={event => setAudience(event.target.value)} maxLength={500} placeholder="예: 온라인 판매를 시작한 1인 브랜드" disabled={busy}/></div></div>
        <div className="field"><label htmlFor="creative-description">제품 설명 <span className="optional">선택</span></label><textarea id="creative-description" value={description} onChange={event => setDescription(event.target.value)} maxLength={3000} rows={4} placeholder="제품의 특징과 사용 장면을 알려주세요." disabled={busy}/></div>
        <div className="creative-two-columns"><div className="field"><label htmlFor="creative-benefits">핵심 혜택 <span className="optional">한 줄에 하나</span></label><textarea id="creative-benefits" value={benefits} onChange={event => setBenefits(event.target.value)} rows={4} placeholder={"빠르게 시작할 수 있어요\n운영 부담을 줄여요"} disabled={busy}/></div><div className="field"><label htmlFor="creative-direction">원하는 방향 <span className="optional">선택</span></label><textarea id="creative-direction" value={direction} onChange={event => setDirection(event.target.value)} maxLength={1000} rows={4} placeholder="피하고 싶은 표현이나 강조할 분위기를 적어주세요." disabled={busy}/></div></div>
      </section>
      <section><div className="section-heading"><div><h2>참고 이미지</h2><p>PNG, JPEG, WebP 파일 1개를 먼저 추가할 수 있어요.</p></div></div>
        <button className="creative-upload" type="button" onClick={() => fileRef.current?.click()} disabled={busy}><ImagePlus aria-hidden="true"/><span><strong>{file ? file.name : "이미지 선택"}</strong><small>{file ? `${(file.size / 1024 / 1024).toFixed(1)} MB` : "최대 10 MB · 선택 사항"}</small></span></button>
        <input ref={fileRef} className="sr-only" type="file" accept="image/png,image/jpeg,image/webp" onChange={event => setFile(event.target.files?.[0] ?? null)} />
        <label className="creative-check"><input type="checkbox" checked={rights} onChange={event => setRights(event.target.checked)} disabled={busy}/><span>제가 제공한 이미지와 사이트 자료를 광고 소재에 사용할 권리가 있음을 확인합니다.</span></label>
      </section>
      <div className="creative-submit-row"><p>생성에는 수 분이 걸릴 수 있으며 완료 전까지 이 화면을 닫아도 괜찮아요.</p><button className="button" disabled={busy}>{busy ? <>생성 준비 중 <LoaderCircle className="spin" aria-hidden="true"/></> : <>AI 광고 초안 만들기 <ArrowRight aria-hidden="true"/></>}</button></div>
      {error && <p className="error" role="alert">{error}</p>}
    </form>
  </>;
}
