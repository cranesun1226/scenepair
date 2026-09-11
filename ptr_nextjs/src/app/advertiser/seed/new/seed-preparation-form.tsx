"use client";

import Link from "next/link";
import { ArrowLeft, ArrowRight, ImagePlus, Leaf, LoaderCircle, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { ApiError } from "@/lib/api";
import { getMe } from "@/lib/auth";
import { createSeedRequestKey, getSeedPreparation, idempotentSeedRequest, mutateSeed, SEED_RIGHTS_NOTICE, seedHeaders, type SeedEnvelope } from "@/lib/seed";
import { uploadForm } from "@/lib/upload";

const MAX_FILE = 10 * 1024 * 1024;
const MAX_TOTAL = 30 * 1024 * 1024;

export function SeedPreparationForm({ initialUrl, productId }: { initialUrl: string; productId: string }) {
  const router = useRouter();
  const firstError = useRef<HTMLDivElement>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const [enabled, setEnabled] = useState<boolean | null>(null);
  const [url, setUrl] = useState(initialUrl);
  const [name, setName] = useState("");
  const [provider, setProvider] = useState("");
  const [description, setDescription] = useState("");
  const [audience, setAudience] = useState("");
  const [price, setPrice] = useState("");
  const [benefits, setBenefits] = useState("");
  const [direction, setDirection] = useState("");
  const [files, setFiles] = useState<File[]>([]);
  const [rights, setRights] = useState(false);
  const [busy, setBusy] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [created, setCreated] = useState<{ id: string; version: number; pendingFiles: File[]; analyze: boolean } | null>(null);
  const [dirty, setDirty] = useState(false);

  useEffect(() => { void getMe().then(me => setEnabled(Boolean(me.advertiser_account?.seed_preparation_enabled))).catch(() => setEnabled(false)); }, []);
  useEffect(() => {
    const leave = (event: BeforeUnloadEvent) => { if (dirty && !busy) { event.preventDefault(); event.returnValue = ""; } };
    window.addEventListener("beforeunload", leave);
    return () => window.removeEventListener("beforeunload", leave);
  }, [busy, dirty]);

  function validate(intent: "draft" | "analyze") {
    const next: Record<string, string> = {};
    if (!url.trim()) next.url = "공개 HTTPS 제품 주소를 입력해주세요.";
    else if (!/^https:\/\//i.test(url.trim())) next.url = "https://로 시작하는 주소를 입력해주세요.";
    if (!rights) next.rights = "자료 사용 권리를 확인해주세요.";
    if (intent === "analyze" && !provider.trim()) next.provider_name = "제품 분석 전 제공자를 입력해주세요.";
    if (benefits.split("\n").filter(value => value.trim()).length > 5) next.benefits = "핵심 혜택은 최대 5개까지 입력할 수 있어요.";
    if (files.some(file => file.size > MAX_FILE)) next.files = "이미지는 파일당 10 MiB까지 올릴 수 있어요.";
    if (files.reduce((sum, file) => sum + file.size, 0) > MAX_TOTAL) next.files = "이미지 원본은 합계 30 MiB까지 올릴 수 있어요.";
    setErrors(next);
    if (Object.keys(next).length) requestAnimationFrame(() => firstError.current?.querySelector<HTMLElement>("[aria-invalid='true']")?.focus());
    return Object.keys(next).length === 0;
  }

  function addFiles(nextFiles: File[]) {
    const merged = [...files, ...nextFiles].slice(0, 3);
    setFiles(merged); setDirty(true);
    if (files.length + nextFiles.length > 3) setErrors(current => ({ ...current, files: "참고 이미지는 최대 3개까지 올릴 수 있어요." }));
  }

  async function create(intent: "draft" | "analyze") {
    if (!validate(intent)) return;
    setBusy(intent); setErrors({});
    try {
      const result = await idempotentSeedRequest<SeedEnvelope>("advertiser/seed-preparations/", {
        method: "POST", timeout: 30_000,
        body: {
          product_id: productId || undefined,
          url: url.trim(),
          manual_input: {
            product_name: name.trim(), provider_name: provider.trim(), description: description.trim(),
            target_audience: audience.trim(), price_text: price.trim(),
            benefits: benefits.split("\n").map(value => value.trim()).filter(Boolean),
            desired_direction: direction.trim(),
          },
          rights_attested: rights,
          rights_notice_version: SEED_RIGHTS_NOTICE,
        },
      });
      await finish(result.preparation.id, result.preparation.lock_version, files, intent === "analyze");
    } catch (caught) { handleError(caught); setBusy(""); }
  }

  async function finish(id: string, initialVersion: number, pendingFiles: File[], analyze: boolean) {
    let version = initialVersion;
    for (let index = 0; index < pendingFiles.length; index += 1) {
      const file = pendingFiles[index];
      try {
        const form = new FormData();
        form.append("file", file);
        form.append("usage", "creative_allowed");
        form.append("rights_attested", "true");
        form.append("rights_notice_version", SEED_RIGHTS_NOTICE);
        await uploadForm(`advertiser/creative-projects/${(await getSeedPreparation(id)).preparation.project_id}/assets/`, form, seedHeaders(createSeedRequestKey(), version));
        version = (await getSeedPreparation(id)).preparation.lock_version;
      } catch (caught) {
        setCreated({ id, version, pendingFiles: pendingFiles.slice(index), analyze });
        setErrors({ files: caught instanceof Error ? caught.message : "일부 이미지를 올리지 못했어요. 실패한 파일만 다시 시도해주세요." });
        setBusy("");
        return;
      }
    }
    if (analyze) {
      const detail = await getSeedPreparation(id);
      await mutateSeed(id, "analyze", detail.preparation.lock_version, { expected_input_version: detail.preparation.input_version });
    }
    setDirty(false);
    router.replace(`/advertiser/seed/${id}`);
  }

  function handleError(caught: unknown) {
    if (caught instanceof ApiError && caught.status === 401) {
      router.replace("/login?return_to=/advertiser/seed/new");
      return;
    }
    const fields = caught instanceof ApiError ? caught.details?.error?.fields : undefined;
    const first = fields ? Object.entries(fields)[0] : undefined;
    setErrors(first ? { [first[0]]: Array.isArray(first[1]) ? first[1].join(" ") : first[1] } : { form: caught instanceof Error ? caught.message : "제품 준비를 저장하지 못했어요." });
  }

  const field = (key: string) => ({ "aria-invalid": Boolean(errors[key]), "aria-describedby": errors[key] ? `${key}-error` : undefined });
  if (enabled === null) return <p role="status">Seed 준비 화면을 불러오는 중…</p>;
  if (!enabled) return <div className="seed-disabled"><Leaf aria-hidden="true" /><h1>Seed 광고 준비를 준비하고 있어요</h1><p>현재 제한된 광고주를 대상으로 운영 검토 흐름을 확인하고 있습니다.</p><Link className="button secondary" href="/advertiser">내 광고로 돌아가기</Link></div>;

  return <div ref={firstError}>
    <Link className="seed-back" href="/advertiser/seed"><ArrowLeft aria-hidden="true" /> 내 Seed 광고 준비</Link>
    <div className="seed-heading seed-form-heading"><div><span className="seed-kicker"><Leaf aria-hidden="true" /> PRODUCT INTAKE</span><h1>Seed 제품 준비</h1><p>공개 제품 URL과 직접 확인할 수 있는 정보만 입력해주세요.</p></div><span className="seed-step-chip">제품 정보 · 1/5</span></div>
    <div className="seed-stage-notice"><strong>지금 결제되지 않습니다.</strong><span>제품과 소재 검토가 끝나도 광고 집행 전에는 조건을 다시 확인합니다.</span></div>
    {errors.form && <p className="seed-form-error" role="alert">{errors.form}</p>}
    <form className="seed-form" onSubmit={event => event.preventDefault()} noValidate>
      <section><div className="seed-section-title"><span>01</span><div><h2>공개 제품 정보</h2><p>페이지 확인이 어려우면 직접 입력한 정보가 운영 검토의 근거가 됩니다.</p></div></div>
        <div className="field"><label htmlFor="seed-url">제품 URL <strong>필수</strong></label><input id="seed-url" value={url} onChange={event => { setUrl(event.target.value); setDirty(true); }} placeholder="https://your-product.com" inputMode="url" autoComplete="url" maxLength={1000} disabled={Boolean(busy)} {...field("url")} />{errors.url && <p id="url-error" className="field-error" role="alert">{errors.url}</p>}</div>
        <div className="seed-two"><div className="field"><label htmlFor="seed-name">제품명 <span>선택</span></label><input id="seed-name" value={name} onChange={event => { setName(event.target.value); setDirty(true); }} maxLength={120} placeholder="분석 후 확인할 수 있어요" /></div><div className="field"><label htmlFor="seed-provider">제품 제공자 <span>검토 전 필수</span></label><input id="seed-provider" value={provider} onChange={event => { setProvider(event.target.value); setDirty(true); }} maxLength={120} placeholder="제조·판매·제공 주체" {...field("provider_name")} />{errors.provider_name && <p id="provider_name-error" className="field-error" role="alert">{errors.provider_name}</p>}</div></div>
        <div className="field"><label htmlFor="seed-description">제품 설명 <span>선택</span></label><textarea id="seed-description" value={description} onChange={event => { setDescription(event.target.value); setDirty(true); }} maxLength={3000} rows={5} placeholder="무엇을 누구에게 제공하는 제품인지 적어주세요." /></div>
        <div className="seed-two"><div className="field"><label htmlFor="seed-audience">주요 고객 <span>선택</span></label><textarea id="seed-audience" value={audience} onChange={event => { setAudience(event.target.value); setDirty(true); }} maxLength={500} rows={3} /></div><div className="field"><label htmlFor="seed-price">가격 설명 <span>선택</span></label><textarea id="seed-price" value={price} onChange={event => { setPrice(event.target.value); setDirty(true); }} maxLength={200} rows={3} placeholder="무료 · 구독 · 일회성" /></div></div>
        <div className="seed-two"><div className="field"><label htmlFor="seed-benefits">핵심 혜택 <span>한 줄에 하나 · 최대 5개</span></label><textarea id="seed-benefits" value={benefits} onChange={event => { setBenefits(event.target.value); setDirty(true); }} rows={5} {...field("benefits")} />{errors.benefits && <p id="benefits-error" className="field-error" role="alert">{errors.benefits}</p>}</div><div className="field"><label htmlFor="seed-direction">제작 방향 <span>선택</span></label><textarea id="seed-direction" value={direction} onChange={event => { setDirection(event.target.value); setDirty(true); }} maxLength={1000} rows={5} placeholder="강조하거나 피하고 싶은 방향" /></div></div>
      </section>
      <section><div className="seed-section-title"><span>02</span><div><h2>참고 이미지와 권리</h2><p>실제 형식을 검사하고 EXIF를 제거한 뒤 비공개로 보관합니다.</p></div></div>
        <button className="seed-upload" type="button" onClick={() => fileInput.current?.click()} disabled={files.length >= 3 || Boolean(busy)}><ImagePlus aria-hidden="true" /><span><strong>참고 이미지 선택</strong><small>JPEG · PNG · WebP, 최대 3개 / 각 10 MiB</small></span></button>
        <input ref={fileInput} className="sr-only" type="file" multiple accept="image/jpeg,image/png,image/webp" onChange={event => addFiles(Array.from(event.target.files ?? []))} />
        {files.length > 0 && <ul className="seed-files">{files.map((file, index) => <li key={`${file.name}-${file.lastModified}`}><span>{file.name}<small>{(file.size / 1024 / 1024).toFixed(1)} MiB</small></span><button type="button" onClick={() => { setFiles(current => current.filter((_, item) => item !== index)); setDirty(true); }} aria-label={`${file.name} 제거`}><X aria-hidden="true" /></button></li>)}</ul>}
        {errors.files && <p id="files-error" className="field-error" role="alert">{errors.files}</p>}
        <label className="seed-rights"><input type="checkbox" checked={rights} onChange={event => { setRights(event.target.checked); setDirty(true); }} {...field("rights")} /><span><strong>자료 사용 권리를 확인합니다.</strong> 제품·사이트·제공 이미지에 대한 권리가 있으며 광고 소재 준비에 사용할 수 있습니다.</span></label>{errors.rights && <p id="rights-error" className="field-error" role="alert">{errors.rights}</p>}
      </section>
      {created && <div className="seed-retry" role="alert"><p>준비 건은 저장했습니다. 실패한 이미지 {created.pendingFiles.length}개만 다시 올릴 수 있어요.</p><button className="button secondary" type="button" onClick={() => { setBusy("retry"); void finish(created.id, created.version, created.pendingFiles, created.analyze); }} disabled={Boolean(busy)}>실패 이미지 다시 시도</button><Link className="text-link" href={`/advertiser/seed/${created.id}`}>저장된 준비 건 보기</Link></div>}
      <div className="seed-form-actions"><p>개인정보가 포함될 수 있어 입력 내용은 이 기기에 자동 저장하지 않습니다.</p><div><button className="button secondary" type="button" onClick={() => void create("draft")} disabled={Boolean(busy)}>{busy === "draft" ? <>저장 중 <LoaderCircle className="spin" /></> : "초안 저장"}</button><button className="button" type="button" onClick={() => void create("analyze")} disabled={Boolean(busy)}>{busy === "analyze" ? <>분석 요청 중 <LoaderCircle className="spin" /></> : <>저장하고 제품 분석하기 <ArrowRight aria-hidden="true" /></>}</button></div></div>
    </form>
  </div>;
}
