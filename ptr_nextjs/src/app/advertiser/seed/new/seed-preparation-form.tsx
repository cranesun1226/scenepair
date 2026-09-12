"use client";

import Link from "next/link";
import { ArrowLeft, ArrowRight, ImagePlus, Leaf, LoaderCircle, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { ApiError } from "@/lib/api";
import { getMe } from "@/lib/auth";
import { getPublicConfig } from "@/lib/config";
import { createSeedRequestKey, getSeedPreparation, idempotentSeedRequest, mutateSeed, SEED_RIGHTS_NOTICE, seedHeaders, type SeedEnvelope } from "@/lib/seed";
import { uploadForm } from "@/lib/upload";
import { useUnsavedChanges } from "@/hooks/use-unsaved-changes";

const MAX_FILE = 10 * 1024 * 1024;
const MAX_TOTAL = 30 * 1024 * 1024;

export function SeedPreparationForm({ initialUrl, productId }: { initialUrl: string; productId: string }) {
  const router = useRouter();
  const firstError = useRef<HTMLDivElement>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const extraFields = useRef<HTMLDetailsElement>(null);
  const imageFields = useRef<HTMLDetailsElement>(null);
  const uploadKeys = useRef(new Map<File, { key: string; version: number }>());
  const [ready, setReady] = useState(false);
  const [aiAvailable, setAiAvailable] = useState(false);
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
  const [created, setCreated] = useState<{ id: string; version: number; pendingFiles: File[]; start: boolean } | null>(null);
  const [dirty, setDirty] = useState(false);

  useEffect(() => {
    void Promise.all([getMe(), getPublicConfig()]).then(([me, config]) => {
      if (!me.authenticated) { router.replace("/login?return_to=/advertiser/seed/new"); return; }
      if (me.status !== "ACTIVE" || !me.required_consents_current) { router.replace(me.next_path ?? "/account/restricted"); return; }
      setAiAvailable(config.ai_creative_available);
      setReady(true);
    }).catch(() => setErrors({ form: "계정 정보를 불러오지 못했어요. 새로고침 후 다시 시도해주세요." }));
  }, [router]);
  useUnsavedChanges(dirty && !busy && !created);

  function validate(intent: "draft" | "start") {
    const next: Record<string, string> = {};
    if (!url.trim()) next.url = "공개 HTTPS 제품 주소를 입력해주세요.";
    else {
      try { const parsed = new URL(url.trim()); if (parsed.protocol !== "https:" || !parsed.hostname.includes(".") || parsed.username || parsed.password) next.url = "공개된 https:// 제품 주소를 입력해주세요."; }
      catch { next.url = "제품 주소를 확인해주세요. 예: https://example.com"; }
    }
    if (!rights) next.rights = "자료 사용 권리를 확인해주세요.";
    if (!provider.trim()) next.provider_name = "제품 제공자를 입력해주세요.";
    if (benefits.split("\n").filter(value => value.trim()).length > 5) next.benefits = "핵심 혜택은 최대 5개까지 입력할 수 있어요.";
    if (files.some(file => file.size > MAX_FILE)) next.files = "이미지는 파일당 10 MiB까지 올릴 수 있어요.";
    if (files.reduce((sum, file) => sum + file.size, 0) > MAX_TOTAL) next.files = "이미지 원본은 합계 30 MiB까지 올릴 수 있어요.";
    setErrors(next);
    if (next.benefits && extraFields.current) extraFields.current.open = true;
    if (next.files && imageFields.current) imageFields.current.open = true;
    if (Object.keys(next).length) requestAnimationFrame(() => firstError.current?.querySelector<HTMLElement>("[aria-invalid='true']")?.focus());
    return Object.keys(next).length === 0;
  }

  function addFiles(nextFiles: File[]) {
    const merged = [...files, ...nextFiles].slice(0, 3);
    setFiles(merged); setDirty(true);
    if (files.length + nextFiles.length > 3) setErrors(current => ({ ...current, files: "참고 이미지는 최대 3개까지 올릴 수 있어요." }));
  }

  async function create(intent: "draft" | "start") {
    if (busy || created || !validate(intent)) return;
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
      setCreated({ id: result.preparation.id, version: result.preparation.lock_version, pendingFiles: files, start: intent === "start" });
      setDirty(false);
      await finish(result.preparation.id, result.preparation.lock_version, files, intent === "start");
    } catch (caught) { handleError(caught); setBusy(""); }
  }

  async function finish(id: string, initialVersion: number, pendingFiles: File[], start: boolean) {
    let version = initialVersion;
    for (let index = 0; index < pendingFiles.length; index += 1) {
      const file = pendingFiles[index];
      try {
        const form = new FormData();
        form.append("file", file);
        form.append("usage", "creative_allowed");
        form.append("rights_attested", "true");
        form.append("rights_notice_version", SEED_RIGHTS_NOTICE);
        const upload = uploadKeys.current.get(file) ?? { key: createSeedRequestKey(), version };
        uploadKeys.current.set(file, upload);
        await uploadForm(`advertiser/creative-projects/${(await getSeedPreparation(id)).preparation.project_id}/assets/`, form, seedHeaders(upload.key, upload.version));
        version = (await getSeedPreparation(id)).preparation.lock_version;
        setCreated({ id, version, pendingFiles: pendingFiles.slice(index + 1), start });
      } catch (caught) {
        setCreated({ id, version, pendingFiles: pendingFiles.slice(index), start });
        setErrors({ files: caught instanceof Error ? caught.message : "일부 이미지를 올리지 못했어요. 실패한 파일만 다시 시도해주세요." });
        setBusy("");
        return;
      }
    }
    if (start) {
      try {
        const detail = await getSeedPreparation(id);
        await mutateSeed(id, "start", detail.preparation.lock_version, {
          expected_input_version: detail.preparation.input_version,
          rights_attested: true,
          rights_notice_version: SEED_RIGHTS_NOTICE,
          auto_generate: true,
        });
      } catch (caught) {
        setCreated({ id, version, pendingFiles: [], start });
        handleError(caught); setBusy(""); return;
      }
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

  const field = (key: string) => ({ "aria-invalid": Boolean(errors[key]), "aria-describedby": errors[key] ? `${key}-error` : undefined, onInput: () => setErrors(current => { const next = { ...current }; delete next[key]; return next; }) });
  if (!ready) return errors.form ? <div className="seed-load-error" role="alert"><p>{errors.form}</p><button className="button secondary" onClick={() => window.location.reload()}>다시 시도</button></div> : <p role="status">광고 만들기 화면을 불러오는 중…</p>;

  return <div ref={firstError}>
    <Link className="seed-back" href="/advertiser"><ArrowLeft aria-hidden="true" /> 내 광고</Link>
    <div className="seed-heading seed-form-heading"><div><span className="seed-kicker"><Leaf aria-hidden="true" /> 광고 만들기</span><h1>어떤 제품을 알릴까요?</h1><p>제품 주소와 제공자를 알려주세요. 자세한 정보는 나중에 보완할 수 있어요.</p></div><span className="seed-step-chip">제품 등록 · 1/3</span></div>
    <form className="seed-form" onSubmit={event => { event.preventDefault(); void create(aiAvailable ? "start" : "draft"); }} noValidate>
      {errors.form && <p className="seed-form-error" role="alert">{errors.form}</p>}
      <fieldset className="seed-input-fields" disabled={Boolean(busy) || Boolean(created)}>
        <legend className="sr-only">제품 정보 입력</legend>
        <section>
          <div className="field"><label htmlFor="seed-url">제품 URL <strong>필수</strong></label><input id="seed-url" value={url} onChange={event => { setUrl(event.target.value); setDirty(true); }} placeholder="https://your-product.com" inputMode="url" autoComplete="url" maxLength={1000} {...field("url")} />{errors.url && <p id="url-error" className="field-error" role="alert">{errors.url}</p>}<small>로그인 없이 볼 수 있는 공개 제품 페이지를 입력해주세요.</small></div>
          <div className="field"><label htmlFor="seed-provider">제품 제공자 <strong>필수</strong></label><input id="seed-provider" value={provider} onChange={event => { setProvider(event.target.value); setDirty(true); }} maxLength={120} placeholder="제품을 운영하는 회사 또는 브랜드명" {...field("provider_name")} />{errors.provider_name && <p id="provider_name-error" className="field-error" role="alert">{errors.provider_name}</p>}</div>
          <label className="seed-rights"><input type="checkbox" checked={rights} onChange={event => { setRights(event.target.checked); setDirty(true); }} {...field("rights")} /><span><strong>자료 사용 권리를 확인합니다.</strong> 제품·사이트·제공 이미지에 대한 권리가 있으며 광고 소재 준비에 사용할 수 있습니다.</span></label>{errors.rights && <p id="rights-error" className="field-error" role="alert">{errors.rights}</p>}
        </section>
        <details ref={extraFields} className="seed-optional">
          <summary><strong>제품 정보를 더 알려주기</strong><span>선택 · 분석에 참고해요</span></summary>
          <div>
            <div className="field"><label htmlFor="seed-name">제품명</label><input id="seed-name" value={name} onChange={event => { setName(event.target.value); setDirty(true); }} maxLength={120} placeholder="제품 또는 서비스 이름" /></div>
            <div className="field"><label htmlFor="seed-description">제품 설명</label><textarea id="seed-description" value={description} onChange={event => { setDescription(event.target.value); setDirty(true); }} maxLength={3000} rows={4} placeholder="무엇을 누구에게 제공하나요?" /></div>
            <div className="seed-two"><div className="field"><label htmlFor="seed-audience">주요 고객</label><textarea id="seed-audience" value={audience} onChange={event => { setAudience(event.target.value); setDirty(true); }} maxLength={500} rows={3} /></div><div className="field"><label htmlFor="seed-price">가격 설명</label><textarea id="seed-price" value={price} onChange={event => { setPrice(event.target.value); setDirty(true); }} maxLength={200} rows={3} placeholder="무료 · 구독 · 일회성" /></div></div>
            <div className="seed-two"><div className="field"><label htmlFor="seed-benefits">핵심 혜택 <span>한 줄에 하나 · 최대 5개</span></label><textarea id="seed-benefits" value={benefits} onChange={event => { setBenefits(event.target.value); setDirty(true); }} rows={3} {...field("benefits")} />{errors.benefits && <p id="benefits-error" className="field-error" role="alert">{errors.benefits}</p>}</div><div className="field"><label htmlFor="seed-direction">제작 방향</label><textarea id="seed-direction" value={direction} onChange={event => { setDirection(event.target.value); setDirty(true); }} maxLength={1000} rows={3} placeholder="강조하거나 피하고 싶은 표현" /></div></div>
          </div>
        </details>
        <details ref={imageFields} className="seed-optional">
          <summary><strong>참고 이미지 추가</strong><span>선택 · {files.length}/3개</span></summary>
          <div><p>제품 사진이나 로고가 있다면 추가해주세요. 소재 준비에만 사용하며 비공개로 보관해요.</p>
            <button className="seed-upload" type="button" onClick={() => fileInput.current?.click()} disabled={files.length >= 3} {...field("files")}><ImagePlus aria-hidden="true" /><span><strong>이미지 선택</strong><small>JPEG · PNG · WebP, 최대 3개 / 각 10 MiB</small></span></button>
            <input ref={fileInput} className="sr-only" type="file" aria-label="참고 이미지 파일" multiple accept="image/jpeg,image/png,image/webp" onChange={event => { addFiles(Array.from(event.target.files ?? [])); event.target.value = ""; }} />
            {files.length > 0 && <ul className="seed-files">{files.map((file, index) => <li key={`${file.name}-${file.lastModified}-${index}`}><span>{file.name}<small>{(file.size / 1024 / 1024).toFixed(1)} MiB</small></span><button type="button" onClick={() => { setFiles(current => current.filter((_, item) => item !== index)); setDirty(true); }} aria-label={`${file.name} 제거`}><X aria-hidden="true" /></button></li>)}</ul>}
            {errors.files && <p id="files-error" className="field-error" role="alert">{errors.files}</p>}
          </div>
        </details>
      </fieldset>
      {created && !busy ? <div className="seed-retry" role="alert"><h2>제품은 저장했어요</h2><p>{created.pendingFiles.length ? `이미지 ${created.pendingFiles.length}개를 다시 올리면 이어서 진행할 수 있어요.` : "AI 제작 시작이 완료되지 않았어요. 저장한 광고에서 이어서 진행할 수 있어요."}</p><button className="button" type="button" onClick={() => { setBusy("retry"); void finish(created.id, created.version, created.pendingFiles, created.start); }}>{created.pendingFiles.length ? "이미지 업로드 다시 시도" : "AI 제작 다시 시도"}</button><Link className="text-link" href={`/advertiser/seed/${created.id}`}>저장된 광고 보기</Link></div> : <div className="seed-form-actions"><p>{aiAvailable ? "제품 분석 후 광고 초안 제작까지 이어져요. 광고 집행이나 결제는 시작되지 않아요." : "지금은 AI 제작을 사용할 수 없어요. 저장 후 다시 이어갈 수 있어요."}</p><div>{aiAvailable && <button className="button secondary" type="button" onClick={() => void create("draft")} disabled={Boolean(busy)}>{busy === "draft" ? <>저장 중 <LoaderCircle className="spin" aria-hidden="true" /></> : "나중에 이어하기"}</button>}<button className="button" type="submit" disabled={Boolean(busy)}>{busy && busy !== "draft" ? <>처리 중 <LoaderCircle className="spin" aria-hidden="true" /></> : aiAvailable ? <>AI로 광고 만들기 <ArrowRight aria-hidden="true" /></> : <>제품 저장 <ArrowRight aria-hidden="true" /></>}</button></div></div>}
    </form>
  </div>;
}
