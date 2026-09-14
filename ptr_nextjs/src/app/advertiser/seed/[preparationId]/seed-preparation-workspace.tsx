"use client";

import Link from "next/link";
import { ArrowLeft, Check, Clock3, Expand, Leaf, LoaderCircle, Pencil, RefreshCw, X } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { ApiError } from "@/lib/api";
import { useUnsavedChanges } from "@/hooks/use-unsaved-changes";
import { getSeedPreparation, idempotentSeedRequest, mutateSeed, SEED_APPROVAL_NOTICE, SEED_APPROVAL_NOTICE_V1, SEED_RIGHTS_NOTICE, type SeedDraft, type SeedEnvelope, type SeedPreparation, type SeedManualInput } from "@/lib/seed";

import { SeedLifecycleActions } from "../seed-lifecycle-actions";

const steps = ["제품 등록", "AI 제작", "확인·완료"];
const tabs = [["work", "현재 작업"], ["product", "제품·경쟁군"], ["history", "검토 이력"]] as const;
const statusStep: Record<string, number> = { draft: 0, analyzing: 1, input_required: 0, product_review_pending: 1, product_changes_requested: 0, rejected: 1, creative_editing: 2, generating: 1, creative_review_pending: 2, prepared: 2, archived: 0, trashed: 0 };
const stageLabel: Record<string, string> = { collect: "공개 페이지를 확인하고 있어요", analyze: "제품과 고객을 분석하고 있어요", plan: "서로 다른 광고 방향을 만들고 있어요", image: "광고 이미지를 제작하고 있어요", render: "문구와 이미지를 합성하고 있어요", validate: "표현과 파일을 확인하고 있어요", finalize: "결과를 정리하고 있어요" };
const eventLabel: Record<string, string> = { created: "준비 건을 만들었습니다", input_updated: "제품 정보를 수정했습니다", analysis_started: "제품 분석을 시작했습니다", analysis_finished: "제품 분석을 마쳤습니다", product_review_requested: "제품 검토를 요청했습니다", product_review_decided: "제품 검토가 처리되었습니다", generation_started: "소재 생성을 시작했습니다", generation_finished: "소재 생성을 마쳤습니다", approval_submitted: "선택 소재의 최종 검토를 요청했습니다", approval_revoked: "소재 승인을 취소했습니다", creative_review_decided: "최종 검토가 처리되었습니다", prepared: "광고 준비를 완료했습니다", archived: "광고를 보관했습니다", trashed: "광고를 휴지통으로 이동했습니다", restored: "광고를 복원했습니다", creative_edit_started: "제품 판정을 유지하고 소재 승인을 해제했습니다" };

function inputForm(input: SeedManualInput) {
  return { product_name: input.product_name ?? "", provider_name: input.provider_name ?? "", description: input.description ?? "", target_audience: input.target_audience ?? "", price_text: input.price_text ?? "", benefits: (input.benefits ?? []).join("\n"), desired_direction: input.desired_direction ?? "" };
}

export function SeedPreparationWorkspace({ preparationId }: { preparationId: string }) {
  const router = useRouter();
  const approveDialog = useRef<HTMLDialogElement>(null);
  const editDialog = useRef<HTMLDialogElement>(null);
  const imageDialog = useRef<HTMLDialogElement>(null);
  const approveButton = useRef<HTMLButtonElement>(null);
  const tabButtons = useRef<Array<HTMLButtonElement | null>>([]);
  const failureCount = useRef(0);
  const formDirty = useRef(false);
  const [preparation, setPreparation] = useState<SeedPreparation | null>(null);
  const [tab, setTab] = useState<"work" | "product" | "history">("work");
  const [editMode, setEditMode] = useState<"" | "product" | "creative">("");
  const [confirmProduct, setConfirmProduct] = useState(false);
  const [confirmCreative, setConfirmCreative] = useState(false);
  const [productUrl, setProductUrl] = useState("");
  useEffect(() => { const mode = new URLSearchParams(window.location.search).get("edit"); if (mode === "product" || mode === "creative") setEditMode(mode); }, []);
  const [selected, setSelected] = useState<string[]>([]);
  const [confirmations, setConfirmations] = useState({ facts: false, rights: false, future_visibility_notice: false, preparation_only: false });
  const [expanded, setExpanded] = useState<SeedDraft | null>(null);
  const [editing, setEditing] = useState<SeedDraft | null>(null);
  const [editCopy, setEditCopy] = useState({ primary_text: "", headline: "", description: "" });
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [networkFailures, setNetworkFailures] = useState(0);
  const [form, setForm] = useState(() => inputForm({}));

  const load = useCallback(async (silent = false) => {
    try {
      const result = await getSeedPreparation(preparationId);
      setPreparation(current => current && current.lock_version > result.preparation.lock_version ? current : result.preparation);
      setError(""); setNetworkFailures(0); failureCount.current = 0;
      if (!formDirty.current) { setForm(inputForm(result.preparation.product_input.manual_input)); setProductUrl(result.preparation.product_input.url); }
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) { router.replace(`/login?return_to=/advertiser/seed/${preparationId}`); return; }
      failureCount.current += 1;
      setNetworkFailures(failureCount.current);
      if (!silent || failureCount.current >= 3) setError(caught instanceof Error ? caught.message : "준비 내용을 불러오지 못했어요.");
    }
  }, [preparationId, router]);

  useEffect(() => { void load(); }, [load]);
  useEffect(() => {
    if (!preparation) return;
    const polling = ["analyzing", "generating", "product_review_pending", "creative_review_pending"].includes(preparation.status);
    if (!polling) return;
    const started = preparation.current_run?.started_at ? Date.now() - new Date(preparation.current_run.started_at).getTime() : 0;
    const interval = preparation.status.includes("review_pending") ? 30_000 : started < 60_000 ? 3_000 : 10_000;
    const timer = document.hidden ? undefined : window.setTimeout(() => void load(true), interval);
    const visible = () => { if (!document.hidden) void load(true); };
    document.addEventListener("visibilitychange", visible);
    return () => { window.clearTimeout(timer); document.removeEventListener("visibilitychange", visible); };
  }, [load, preparation]);

  const chosenDrafts = useMemo(() => (preparation?.drafts ?? []).filter(draft => draft.current_revision && selected.includes(draft.current_revision.id)), [preparation?.drafts, selected]);
  const allConfirmed = Object.values(confirmations).every(Boolean);
  const savedInput = preparation?.product_input.manual_input;
  const inputDirty = Boolean((preparation?.allowed_actions.includes("update") || preparation?.allowed_actions.includes("edit_product")) && savedInput && (productUrl !== preparation?.product_input.url || Object.entries(form).some(([key, value]) => value !== (key === "benefits" ? (savedInput.benefits ?? []).join("\n") : savedInput[key as keyof typeof savedInput] ?? ""))));
  useUnsavedChanges(inputDirty && !busy);

  function changeForm(key: keyof typeof form, value: string) {
    formDirty.current = true;
    setMessage("");
    setForm(current => ({ ...current, [key]: value }));
  }


  async function action(name: string, body: unknown, busyName = name) {
    if (!preparation) return;
    setBusy(busyName); setError("");
    try {
      const result = await mutateSeed(preparation.id, name, preparation.lock_version, body);
      setPreparation(result.preparation);
      return result;
    } catch (caught) { handleError(caught); }
    finally { setBusy(""); }
  }

  async function saveInput(analyze = false) {
    if (!preparation || busy) return;
    if (form.benefits.split("\n").filter(value => value.trim()).length > 5) { setError("핵심 혜택은 최대 5개까지 입력해주세요."); return; }
    if (preparation.allowed_actions.includes("edit_product") && inputDirty && !confirmProduct) { setError("제품 정보 변경 시 제품 판정·소재·승인이 무효화되는 것을 확인해주세요."); return; }
    setBusy(analyze ? "analyze" : "save"); setError(""); setMessage("");
    try {
      const result = await idempotentSeedRequest<SeedEnvelope>(`advertiser/seed-preparations/${preparation.id}/`, {
        method: "PATCH", version: preparation.lock_version,
        body: { url: productUrl, confirm_invalidation: confirmProduct, manual_input: { ...form, benefits: form.benefits.split("\n").map(value => value.trim()).filter(Boolean) }, rights_attested: true, rights_notice_version: SEED_RIGHTS_NOTICE },
      });
      setPreparation(result.preparation);
      setForm(inputForm(result.preparation.product_input.manual_input));
      formDirty.current = false;
      setEditMode(""); setConfirmProduct(false);
      setMessage("제품 정보를 저장했어요.");
      if (analyze) {
        const nextAction = result.preparation.status === "draft" ? "start" : "resume";
        const analyzed = await mutateSeed(preparation.id, nextAction, result.preparation.lock_version, nextAction === "start" ? {
          expected_input_version: result.preparation.input_version,
          rights_attested: true,
          rights_notice_version: SEED_RIGHTS_NOTICE,
          auto_generate: true,
        } : {
          expected_input_version: result.preparation.input_version,
          confirm_continue: true,
        });
        setPreparation(analyzed.preparation);
      }
    } catch (caught) { handleError(caught); }
    finally { setBusy(""); }
  }

  async function approve() {
    if (!preparation) return;
    const basis = preparation.workflow_version === 2
      ? { product_assessment_id: preparation.current_product_assessment?.id }
      : { product_review_id: preparation.current_product_review?.id };
    if (!Object.values(basis)[0]) return;
    const result = await action("approve", {
      expected_input_version: preparation.input_version,
      revision_ids: selected,
      ...basis,
      notice_version: preparation.workflow_version === 2 ? SEED_APPROVAL_NOTICE : SEED_APPROVAL_NOTICE_V1,
      confirmations,
    }, "approve");
    if (result) closeApprove();
  }

  function openApprove() { setError(""); setConfirmations({ facts: false, rights: false, future_visibility_notice: false, preparation_only: false }); approveDialog.current?.showModal(); }
  function closeApprove() { approveDialog.current?.close(); approveButton.current?.focus(); }
  function openEdit(draft: SeedDraft) {
    const copy = draft.current_revision?.payload.copy;
    setError("");
    setEditing(draft); setConfirmCreative(false);
    setEditCopy({
      primary_text: copy?.primary_text ?? "",
      headline: copy?.headline ?? "",
      description: copy?.description ?? "",
    });
    editDialog.current?.showModal();
  }
  function closeEdit() { editDialog.current?.close(); setEditing(null); }
  async function saveCopy() {
    if (!preparation || !editing?.current_revision) return;
    setBusy("edit-copy"); setError("");
    try {
      const result = await idempotentSeedRequest<SeedEnvelope>(`advertiser/seed-preparations/${preparation.id}/drafts/${editing.id}/`, {
        method: "PATCH",
        version: preparation.lock_version,
        body: { base_revision_id: editing.current_revision.id, copy: editCopy, confirm_invalidation: confirmCreative },
      });
      setPreparation(result.preparation);
      setSelected(current => current.filter(id => id !== editing.current_revision?.id));
      closeEdit();
    } catch (caught) { handleError(caught); }
    finally { setBusy(""); }
  }
  function regenerate(draft: SeedDraft, scope: "copy" | "image" | "concept") {
    const confirmInvalidation = ["prepared", "creative_review_pending"].includes(preparation?.status ?? "");
    if (confirmInvalidation && !window.confirm("제품 판정과 기존 소재는 유지됩니다. 새 소재 제작을 시작하면 최종 승인이 해제되어 다시 확인해야 합니다. 계속할까요?")) return;
    const instruction = window.prompt(
      "추가로 반영할 방향이 있다면 입력해주세요. 바로 진행하려면 비워두세요.",
      "",
    );
    if (instruction === null) return;
    if (instruction.length > 1000) {
      setError("추가 제작 방향은 1,000자 이하로 입력해주세요.");
      return;
    }
    void action(
      `drafts/${draft.id}/regenerate`,
      { base_revision_id: draft.current_revision?.id ?? null, scope, instruction, confirm_invalidation: confirmInvalidation },
      `regen-${draft.id}`,
    );
  }
  function handleError(caught: unknown) {
    if (caught instanceof ApiError && ["VERSION_CONFLICT", "APPROVAL_STALE", "NOTICE_STALE"].includes(caught.code)) {
      setSelected([]);
      setConfirmations({ facts: false, rights: false, future_visibility_notice: false, preparation_only: false });
      approveDialog.current?.close();
      void load().then(() => setError("다른 화면에서 내용이 변경되었습니다. 최신 내용을 불러왔으니 다시 확인해주세요."));
      return;
    }
    setError(caught instanceof Error ? caught.message : "요청을 처리하지 못했어요.");
  }

  if (!preparation && !error) return <div className="seed-detail-skeleton" role="status"><LoaderCircle className="spin" /> 광고 준비 내용을 불러오는 중…</div>;
  if (!preparation) return <div className="seed-load-error" role="alert"><p>{error}</p><button className="button secondary" onClick={() => void load()}><RefreshCw /> 다시 시도</button></div>;
  const currentStep = statusStep[preparation.status] ?? 0;
  const editable = preparation.allowed_actions.includes("update") || (editMode === "product" && preparation.allowed_actions.includes("edit_product"));
  const creativeConfirmationNeeded = ["prepared", "creative_review_pending"].includes(preparation.status);
  const parked = ["archived", "trashed"].includes(preparation.status);
  const waiting = preparation.status === "product_review_pending" || preparation.status === "creative_review_pending";
  const selectionNeedsReview = selected.some(id => preparation.approval_readiness.review_required_revision_ids.includes(id));

  return <>
    <Link className="seed-back" href="/advertiser"><ArrowLeft aria-hidden="true" /> 내 광고</Link>
    <div className="seed-detail-heading"><div><span className={`seed-status seed-status-${preparation.status}`}>{preparation.status === "prepared" ? "광고 준비 완료" : preparation.status_label}</span><h1>{preparation.resolved_product?.name || preparation.product_input.manual_input.product_name || safeHostname(preparation.product_input.url) || "보관된 광고 준비"}</h1><p>{safeHostname(preparation.product_input.url)}</p></div><SeedLifecycleActions id={preparation.id} version={preparation.lock_version} name={preparation.product_input.manual_input.product_name || safeHostname(preparation.product_input.url)} status={preparation.status} actions={preparation.allowed_actions} disabled={Boolean(busy) || inputDirty} onUpdated={(updated, notice) => { setPreparation(updated); setMessage(notice); setEditMode(""); }} /></div>
    <ol className="seed-progress" aria-label="광고 준비 단계">{steps.map((label, index) => <li key={label} aria-current={index === currentStep ? "step" : undefined} className={index < currentStep ? "complete" : index === currentStep ? "current" : ""}><span>{index < currentStep ? <Check aria-hidden="true" /> : index + 1}</span><strong>{label}</strong></li>)}</ol>
    {preparation.status !== "prepared" && !parked && <p className="seed-safety-note">광고 준비 중에는 결제나 집행이 시작되지 않아요.</p>}
    {preparation.migration_state !== "ready" && <div className="seed-warning" role="status">이전 광고 기록을 안전하게 연결하고 있어요. 원본 기록은 바꾸지 않으며 연결이 끝나면 이 화면에서 이어갈 수 있어요.</div>}
    {!preparation.capabilities.can_start_ai && editable && <div className="seed-warning" role="status">지금은 AI 제작을 사용할 수 없어요. 제품 정보는 저장되며 기능이 복구된 뒤 직접 이어갈 수 있어요.</div>}
    {preparation.current_product_assessment?.outcome === "input_required" && <div className="seed-warning" role="status">AI 제작 전 제품 정보를 조금 더 확인해야 해요. 요청된 항목을 보완해주세요.</div>}
    {preparation.cohort_needs_review && <div className="seed-warning" role="alert">경쟁군 운영 기준이 변경되어 새 승인 전 제품 재검토가 필요합니다.</div>}
    {message && <p className="success-message" role="status">{message}</p>}
    {error && <div className="seed-form-error" role="alert">{error}{networkFailures >= 3 && <button className="text-link" onClick={() => void load()}>수동으로 다시 불러오기</button>}</div>}
    <div className="seed-card-actions">
      {preparation.allowed_actions.includes("edit_product") && <button className="button small secondary" disabled={Boolean(busy)} onClick={() => { setEditMode("product"); setTab("work"); }}>제품 정보 수정</button>}
      {preparation.allowed_actions.includes("edit_draft") && <button className="button small secondary" disabled={Boolean(busy) || inputDirty} onClick={() => { setEditMode("creative"); setTab("work"); }}>소재 수정</button>}
      {editMode && <button className="button small secondary" disabled={Boolean(busy)} onClick={() => { if (inputDirty && !window.confirm("저장하지 않은 제품 변경을 버릴까요?")) return; setForm(inputForm(preparation.product_input.manual_input)); setProductUrl(preparation.product_input.url); formDirty.current = false; setEditMode(""); setConfirmProduct(false); }}>편집 닫기</button>}
    </div>
    <div className="seed-tabs" role="tablist" aria-label="준비 상세">{tabs.map(([key, label], index) => <button key={key} ref={element => { tabButtons.current[index] = element; }} id={`seed-tab-${key}`} role="tab" aria-selected={tab === key} aria-controls={`seed-panel-${key}`} tabIndex={tab === key ? 0 : -1} onClick={() => setTab(key)} onKeyDown={event => {
      const next = event.key === "ArrowRight" ? (index + 1) % tabs.length : event.key === "ArrowLeft" ? (index + tabs.length - 1) % tabs.length : event.key === "Home" ? 0 : event.key === "End" ? tabs.length - 1 : null;
      if (next !== null) { event.preventDefault(); setTab(tabs[next][0]); tabButtons.current[next]?.focus(); }
    }}>{label}</button>)}</div>

    {tab === "work" && <div className="seed-work" role="tabpanel" id="seed-panel-work" aria-labelledby="seed-tab-work" tabIndex={0}>
      {editable && <section className="seed-work-panel"><div className="seed-section-title"><span>01</span><div><h2>{preparation.status === "input_required" ? "제품 정보를 보완해주세요" : preparation.status === "product_changes_requested" ? "운영팀 요청을 반영해주세요" : "저장된 제품 정보"}</h2><p>{preparation.current_review?.public_reason || "정보를 확인하고 분석을 시작하세요. 변경한 내용은 함께 저장돼요."}</p></div></div>
        {preparation.current_review?.requested_fields?.length ? <p className="seed-requested-fields">보완 항목 · {preparation.current_review.requested_fields.join(" · ")}</p> : null}
        <div className="field"><label htmlFor="detail-url">제품 URL</label><input id="detail-url" type="url" value={productUrl} maxLength={1000} disabled={Boolean(busy)} onChange={event => { formDirty.current = true; setProductUrl(event.target.value); }} /></div>
        <div className="seed-two"><div className="field"><label htmlFor="detail-name">제품명</label><input id="detail-name" disabled={Boolean(busy)} value={form.product_name} maxLength={120} onChange={event => changeForm("product_name", event.target.value)} /></div><div className="field"><label htmlFor="detail-provider">제품 제공자 <strong>필수</strong></label><input id="detail-provider" disabled={Boolean(busy)} value={form.provider_name} maxLength={120} onChange={event => changeForm("provider_name", event.target.value)} /></div></div>
        <div className="field"><label htmlFor="detail-description">제품 설명</label><textarea id="detail-description" disabled={Boolean(busy)} value={form.description} maxLength={3000} rows={4} onChange={event => changeForm("description", event.target.value)} /></div>
        <div className="seed-two"><div className="field"><label htmlFor="detail-audience">주요 고객</label><textarea id="detail-audience" disabled={Boolean(busy)} value={form.target_audience} maxLength={500} rows={3} onChange={event => changeForm("target_audience", event.target.value)} /></div><div className="field"><label htmlFor="detail-price">가격 설명</label><textarea id="detail-price" disabled={Boolean(busy)} value={form.price_text} maxLength={200} rows={3} onChange={event => changeForm("price_text", event.target.value)} /></div></div>
        <div className="field"><label htmlFor="detail-benefits">핵심 혜택 · 한 줄에 하나</label><textarea id="detail-benefits" disabled={Boolean(busy)} value={form.benefits} rows={4} onChange={event => changeForm("benefits", event.target.value)} /></div>
        <div className="field"><label htmlFor="detail-direction">제작 방향 · 선택</label><textarea id="detail-direction" value={form.desired_direction} maxLength={1000} rows={3} disabled={Boolean(busy)} onChange={event => changeForm("desired_direction", event.target.value)} /></div>
        {preparation.allowed_actions.includes("edit_product") && <label className="seed-invalidation-notice"><input type="checkbox" checked={confirmProduct} onChange={event => setConfirmProduct(event.target.checked)} />제품 정보를 변경하면 기존 제품 판정·소재·승인이 무효화되어 다시 검증해야 하는 것을 확인합니다. 소재 문구만 바꾸려면 소재 수정을 이용해주세요.</label>}
        <div className="seed-inline-actions"><button className="button secondary" onClick={() => void saveInput()} disabled={Boolean(busy)}>{busy === "save" ? "저장 중…" : "변경 내용 저장"}</button><button className="button" onClick={() => void saveInput(true)} disabled={Boolean(busy) || !form.provider_name.trim() || !preparation.capabilities.can_start_ai}>{busy === "analyze" ? "저장하고 AI 제작 시작 중…" : "저장하고 AI 제작"}</button></div>
      </section>}

      {["analyzing", "generating"].includes(preparation.status) && <section className="seed-processing" role="status" aria-live="polite"><LoaderCircle className="spin" aria-hidden="true" /><div><h2>{stageLabel[preparation.current_run?.stage ?? ""] || "결과를 준비하고 있어요"}</h2><p>시작 {preparation.current_run?.started_at ? relativeTime(preparation.current_run.started_at) : "잠시 전"} · 3개 중 {preparation.current_run?.ready_count ?? 0}개 준비</p><ol className="seed-job-progress"><li className="complete">페이지 확인</li><li className={preparation.current_run?.stage === "analyze" ? "current" : "complete"}>제품 이해</li><li className={["plan", "image", "render"].includes(preparation.current_run?.stage ?? "") ? "current" : ["validate", "finalize"].includes(preparation.current_run?.stage ?? "") ? "complete" : ""}>문구와 이미지 제작</li><li className={["validate", "finalize"].includes(preparation.current_run?.stage ?? "") ? "current" : ""}>완성도 확인</li></ol>{preparation.current_run?.started_at && Date.now() - new Date(preparation.current_run.started_at).getTime() > 120_000 && <strong>처리가 지연되고 있어요. 잠시 후 다시 확인해주세요.</strong>}</div><button className="button secondary" onClick={() => void action("cancel-run", { run_id: preparation.current_run?.id }, "cancel")} disabled={Boolean(busy)}>AI 제작 취소</button></section>}

      {waiting && <section className="seed-waiting"><Clock3 aria-hidden="true" /><div><h2>{preparation.status === "product_review_pending" ? "확인이 필요한 제품 항목을 검토하고 있어요" : "선택 소재의 예외 항목을 검토하고 있어요"}</h2><p>자동 판정으로 확정하기 어려운 항목만 운영팀이 확인합니다. 요청한 지 {preparation.current_review?.requested_at ? relativeTime(preparation.current_review.requested_at) : "잠시"} 지났어요.</p></div><button className="button secondary" onClick={() => preparation.status === "product_review_pending" ? void action("cancel-review", { review_id: preparation.current_review?.id }, "cancel-review") : void action("revoke-approval", { batch_id: preparation.active_batch?.id, reason: "사용자가 수정을 위해 승인을 취소함" }, "revoke")} disabled={Boolean(busy)}>{preparation.status === "product_review_pending" ? "검토 취소 후 수정" : "선택 변경"}</button></section>}

      {preparation.origin === "legacy_import" && preparation.status === "creative_editing" && (!preparation.current_product_assessment || preparation.pause_reason === "CONTINUE_AUTHORIZATION_REQUIRED") && <section className="seed-waiting"><RefreshCw aria-hidden="true" /><div><h2>이전 광고 초안을 현재 기준으로 확인해주세요</h2><p>원본과 복사한 소재는 바꾸지 않고 제품 분석과 완성도 검사만 실행합니다. 새 이미지는 만들지 않아요.</p></div><button className="button" onClick={() => void action("revalidate-import", { expected_input_version: preparation.input_version, rights_attested: true, rights_notice_version: SEED_RIGHTS_NOTICE }, "revalidate")} disabled={Boolean(busy) || !preparation.capabilities.can_start_ai}>{busy === "revalidate" ? "검사 시작 중…" : "이전 소재 검사하고 계속"}</button></section>}

      {preparation.status === "rejected" && <section className="seed-rejected"><h2>이 준비 건은 접수가 어렵습니다.</h2><p>{preparation.current_review?.public_reason || "제품의 접수 기준을 확인해주세요."}</p><span>제품 내용을 변경했다면 이 건을 보관한 뒤 새로 준비해주세요.</span></section>}

      {(["creative_editing", "generating"].includes(preparation.status) || (editMode === "creative" && preparation.allowed_actions.includes("edit_draft"))) && <section className="seed-creative-panel"><div className="seed-section-title"><span>03</span><div><h2>서로 다른 광고 방향을 비교하세요</h2><p>이미지와 문구를 확인하고 사용할 소재를 1~3개 선택해주세요.</p></div></div>
        {preparation.drafts.length === 0 && preparation.status === "creative_editing" ? <div className="seed-generate-empty"><Leaf aria-hidden="true" /><h3>사용할 수 있는 광고 초안이 없어요.</h3><p>{preparation.workflow_version === 1 ? "기존 제품 검토 결과로 광고 초안을 만들 수 있어요." : "AI 제작을 다시 이어가거나 제품 정보를 보완해주세요."}</p><button className="button" onClick={() => void action(preparation.workflow_version === 1 ? "generate" : "resume", preparation.workflow_version === 1 ? { expected_input_version: preparation.input_version } : { expected_input_version: preparation.input_version, confirm_continue: true })} disabled={Boolean(busy) || (preparation.workflow_version === 2 && !preparation.capabilities.can_start_ai)}>AI 제작 이어가기</button></div> : <div className="seed-creative-grid">{preparation.drafts.map(draft => <CreativeCard key={draft.id} preparation={preparation} draft={draft} selected={Boolean(draft.current_revision && selected.includes(draft.current_revision.id))} disabled={Boolean(busy) || preparation.status === "generating"} onSelect={() => draft.current_revision && setSelected(current => current.includes(draft.current_revision!.id) ? current.filter(id => id !== draft.current_revision!.id) : current.length < 3 ? [...current, draft.current_revision!.id] : current)} onExpand={() => { setExpanded(draft); imageDialog.current?.showModal(); }} onEdit={() => openEdit(draft)} onRegenerate={scope => regenerate(draft, scope)} />)}</div>}
        {preparation.drafts.length > 0 && preparation.status === "creative_editing" && <div className="seed-selection-bar"><div aria-live="polite"><strong>{selected.length}개 선택</strong><span>향후 광고비 안내 {(selected.length * 10_000).toLocaleString("ko-KR")}원 · 현재 결제액 0원</span></div><button ref={approveButton} className="button" disabled={selected.length === 0} onClick={openApprove}>{selected.length ? `선택한 ${selected.length}개로 준비 완료` : "소재를 선택해주세요"}</button></div>}
      </section>}

      {preparation.status === "prepared" && <section className="seed-prepared"><span><Check aria-hidden="true" /></span><div><p>포투런 준비 검토 완료</p><h2>광고 준비가 완료되었습니다.</h2><p>승인 소재 {preparation.active_batch?.budget_notice.selected_count ?? 0}개 · {preparation.cohort?.name}</p><time dateTime={preparation.prepared_at ?? undefined}>{preparation.prepared_at && new Intl.DateTimeFormat("ko-KR", { dateStyle: "long", timeStyle: "short" }).format(new Date(preparation.prepared_at))}</time></div><div className="seed-prepared-actions">{preparation.can_enroll && preparation.active_batch ? <Link className="button" href={`/advertiser/seed/${preparation.id}/checkout`}>테스트 참가 신청</Link> : <span className="small-text">{preparation.enrollment_block_reason === "ACTIVE_ENROLLMENT" ? <Link className="button" href="/advertiser/seed/enrollments">진행 중인 참가 확인</Link> : "테스트 참가가 열리면 이곳에서 다음 단계를 안내해요."}</span>}{preparation.enrollment_block_reason === "ACTIVE_ENROLLMENT" && <small>수정하려면 먼저 참가 주문을 취소해주세요.</small>}</div>{preparation.active_batch && <div className="seed-approved-grid">{preparation.active_batch.items.map(item => <article key={item.revision_id}><img src={`${item.content_url}?variant=thumbnail`} alt={`승인 소재 ${item.slot}: ${item.payload.copy?.headline ?? "광고 이미지"}`} /><div><span>승인 소재 {item.slot}</span><strong>{item.payload.copy?.headline}</strong><p>{item.payload.copy?.primary_text}</p><small>자세히 알아보기 · {safeHostname(item.destination_url)}</small></div></article>)}</div>}<div className="seed-prepared-note"><strong>테스트 결제 · 실제 청구 없음</strong><br />테스트 광고비 {(preparation.active_batch?.budget_notice.total_amount ?? 0).toLocaleString("ko-KR")}원 · 광고는 자동 집행되지 않습니다.</div></section>}

      {parked && <section className="seed-archived"><h2>{preparation.content_purged_at ? "광고 내용이 영구 삭제되었습니다." : preparation.status === "archived" ? "보관한 광고입니다." : "휴지통에 있는 광고입니다."}</h2><p>{preparation.content_purged_at ? "삭제한 입력과 소재는 복원할 수 없습니다. 참가·결제 기록은 별도로 유지됩니다." : preparation.status === "archived" ? "제품 정보와 완성 소재를 보관하고 있어요. 자동 삭제되지 않으며 다시 작업할 수 있어요." : preparation.purge_after ? `${new Intl.DateTimeFormat("ko-KR", { dateStyle: "long", timeStyle: "short" }).format(new Date(preparation.purge_after))} 이후 광고 입력과 소재가 영구 삭제됩니다. 그 전에는 상단 광고 관리 메뉴에서 복원할 수 있어요.` : "광고 삭제 상태를 확인해주세요."}</p><Link className="button secondary" href="/advertiser">목록으로 돌아가기</Link>{!preparation.content_purged_at && preparation.drafts.length > 0 && <div className="seed-approved-grid">{preparation.drafts.map(draft => draft.current_revision?.final_asset && <article key={draft.id}><img src={`${draft.current_revision.final_asset.content_url}?variant=thumbnail`} alt={`보관 소재 ${draft.slot}`} /><p>{draft.current_revision.payload.copy?.headline}</p></article>)}</div>}</section>}

    </div>}

    {tab === "product" && <section className="seed-product-panel" role="tabpanel" id="seed-panel-product" aria-labelledby="seed-tab-product" tabIndex={0}><h2>제품·경쟁군</h2>{preparation.current_product_assessment && <p className={`seed-assessment seed-assessment-${preparation.current_product_assessment.outcome}`}><strong>{assessmentLabel(preparation.current_product_assessment.outcome)}</strong>{preparation.current_product_assessment.reason_codes.length > 0 && <span>{preparation.current_product_assessment.reason_codes.join(" · ")}</span>}</p>}<dl><div><dt>제품명</dt><dd>{preparation.resolved_product?.name || preparation.product_input.manual_input.product_name || "분석 전"}</dd></div><div><dt>제품 제공자</dt><dd>{preparation.resolved_product?.provider_name || preparation.product_input.manual_input.provider_name || "확인 전"}</dd></div><div><dt>제품 URL</dt><dd><a href={preparation.product_input.url} target="_blank" rel="noreferrer">{preparation.product_input.url}</a></dd></div><div><dt>제품 설명</dt><dd>{preparation.resolved_product?.description || preparation.product_input.manual_input.description || "분석 전"}<small>사용자 제공 / 페이지에서 확인 / AI 가설을 구분해 표시합니다.</small></dd></div><div><dt>주요 고객</dt><dd>{preparation.resolved_product?.target_audience || preparation.product_input.manual_input.target_audience || "분석 전"}</dd></div><div><dt>해결 문제</dt><dd>{preparation.analysis?.competitive_profile?.problem || "분석 전"}<small>AI가 정리한 가설이며 내부 적합성 검사는 외부 플랫폼 승인을 보장하지 않습니다.</small></dd></div><div><dt>구매 맥락</dt><dd>{preparation.analysis?.competitive_profile?.purchase_context || "분석 전"}</dd></div><div><dt>전환 난이도</dt><dd>{difficultyLabel(preparation.analysis?.competitive_profile?.conversion_difficulty)}</dd></div><div><dt>가격 설명</dt><dd>{preparation.resolved_product?.price_text || preparation.product_input.manual_input.price_text || "제공 정보 없음"}</dd></div><div className="cohort"><dt>확정 경쟁군</dt><dd>{preparation.cohort ? <><strong>{preparation.cohort.name}</strong><p>{preparation.cohort.target_customer} · {preparation.cohort.problem}</p><small>{preparation.cohort.purchase_context}</small></> : "AI 확인 후 확정"}</dd></div></dl>{Boolean(preparation.analysis?.warnings?.length || preparation.analysis?.policy_flags?.length) && <div className="seed-analysis-warnings"><h3>확인할 항목</h3>{preparation.analysis?.warnings?.map(item => <p key={item.code}><strong>{item.code}</strong>{item.message}</p>)}{preparation.analysis?.policy_flags?.map(item => <p key={item.code}><strong>{item.severity === "block" ? "필수 확인" : "주의"}</strong>{item.reason}</p>)}</div>}{preparation.analysis_sources.length > 0 && <div className="seed-analysis-sources"><h3>확인한 출처</h3><ul>{preparation.analysis_sources.map(source => <li key={source.id}><span>{source.kind === "manual" ? "사용자 제공" : "페이지에서 확인"}</span>{source.url ? <a href={source.url} target="_blank" rel="noreferrer">{source.title || new URL(source.url).hostname}</a> : <strong>{source.title}</strong>}</li>)}</ul></div>}</section>}

    {tab === "history" && <section className="seed-history" role="tabpanel" id="seed-panel-history" aria-labelledby="seed-tab-history" tabIndex={0}><h2>검토 이력</h2>{preparation.public_history.length ? <ol>{preparation.public_history.map(item => <li key={item.id}><span /><div><strong>{eventLabel[item.event_type] || item.event_type}</strong>{item.public_reason && <p>{item.public_reason}</p>}<time dateTime={item.occurred_at}>{new Intl.DateTimeFormat("ko-KR", { dateStyle: "medium", timeStyle: "short" }).format(new Date(item.occurred_at))}</time></div></li>)}</ol> : <p>아직 기록이 없습니다.</p>}</section>}

    <dialog ref={approveDialog} aria-labelledby="seed-approval-title" className="seed-approval-dialog" onCancel={event => { if (busy) event.preventDefault(); }} onClose={() => approveButton.current?.focus()}><div className="seed-dialog-heading"><div><span>최종 확인</span><h2 id="seed-approval-title">선택한 소재를 승인할까요?</h2></div><button onClick={closeApprove} disabled={Boolean(busy)} aria-label="승인 확인 닫기"><X /></button></div><div className="seed-approval-items">{chosenDrafts.map(draft => <article key={draft.id}>{draft.current_revision?.final_asset && <img src={draft.current_revision.final_asset.content_url} alt={`승인 소재 ${draft.slot}`} />}<div><strong>소재 {draft.slot} · {draft.current_revision?.payload.copy?.headline}</strong><p>{draft.current_revision?.payload.copy?.primary_text}</p><small>{preparation.resolved_product?.provider_name} · {safeHostname(preparation.product_input.url)}</small></div></article>)}</div><div className="seed-budget"><div><span>소재당 안내</span><strong>10,000원</strong></div><div><span>향후 광고비 안내</span><strong>{(selected.length * 10_000).toLocaleString("ko-KR")}원</strong></div><div><span>현재 결제액</span><strong>0원</strong></div></div><div className="seed-confirmations">{[
      ["facts", "제품 설명과 광고 문구가 사실이며 표시된 제품 제공자가 맞는지 확인했습니다."],
      ["rights", "이미지·브랜드·사이트 자료를 광고 소재로 사용할 권리가 있습니다."],
      ["future_visibility_notice", "향후 경쟁 풀 참가 시 제품명·URL·집행 소재가 같은 경쟁군 참가자에게 공개될 수 있으며, 이번 단계에서는 공개되지 않음을 확인했습니다."],
      ["preparation_only", "지금은 소재 준비 승인만 하며 결제·광고 집행은 진행되지 않고 실제 참가 시 조건을 다시 승인함을 확인했습니다."],
    ].map(([key, label]) => <label key={key}><input type="checkbox" checked={confirmations[key as keyof typeof confirmations]} onChange={event => setConfirmations(value => ({ ...value, [key]: event.target.checked }))} /><span>{label}</span></label>)}</div>{selectionNeedsReview && <p className="seed-warning">선택한 소재에 자동 확정하기 어려운 항목이 있어 승인 후 예외 검토가 진행됩니다.</p>}{error && <p className="seed-form-error" role="alert">{error}</p>}<button className="button full" onClick={() => void approve()} disabled={!allConfirmed || busy === "approve"}>{busy === "approve" ? "확인 중…" : selectionNeedsReview ? "선택한 소재 승인하고 검토 요청" : `선택한 ${selected.length}개로 준비 완료`}</button></dialog>

    <dialog ref={editDialog} aria-labelledby="seed-edit-title" className="seed-edit-dialog" onCancel={event => { if (busy) event.preventDefault(); else setEditing(null); }}>
      <div className="seed-dialog-heading"><div><span>직접 수정</span><h2 id="seed-edit-title">소재 {editing?.slot} 문구 수정</h2></div><button onClick={closeEdit} disabled={Boolean(busy)} aria-label="문구 수정 닫기"><X /></button></div>
      <div className="seed-edit-fields">
        <div className="field"><label htmlFor="seed-edit-headline">제목 <small>{editCopy.headline.length}/60</small></label><input id="seed-edit-headline" value={editCopy.headline} maxLength={60} onChange={event => setEditCopy(value => ({ ...value, headline: event.target.value }))} /></div>
        <div className="field"><label htmlFor="seed-edit-primary">본문 <small>{editCopy.primary_text.length}/500</small></label><textarea id="seed-edit-primary" value={editCopy.primary_text} maxLength={500} rows={6} onChange={event => setEditCopy(value => ({ ...value, primary_text: event.target.value }))} /></div>
        <div className="field"><label htmlFor="seed-edit-description">설명 <small>{editCopy.description.length}/100</small></label><input id="seed-edit-description" value={editCopy.description} maxLength={100} onChange={event => setEditCopy(value => ({ ...value, description: event.target.value }))} /></div>
      </div>
      {creativeConfirmationNeeded && <label className="seed-invalidation-notice"><input type="checkbox" checked={confirmCreative} onChange={event => setConfirmCreative(event.target.checked)} />제품 판정과 다른 소재는 유지됩니다. 저장하면 최종 승인이 해제되며 소재를 다시 확인하고 승인해야 합니다.</label>}
      {error && <p className="seed-form-error" role="alert">{error}</p>}<div className="seed-edit-actions"><button className="button secondary" onClick={closeEdit} disabled={Boolean(busy)}>취소</button><button className="button" onClick={() => void saveCopy()} disabled={busy === "edit-copy" || (creativeConfirmationNeeded && !confirmCreative) || !editCopy.headline.trim() || !editCopy.primary_text.trim()}>{busy === "edit-copy" ? "저장 중…" : "새 버전으로 저장"}</button></div>
    </dialog>

    <dialog ref={imageDialog} aria-label={`소재 ${expanded?.slot ?? ""} 원본 이미지`} className="seed-image-dialog"><button onClick={() => imageDialog.current?.close()} aria-label="원본 이미지 닫기"><X /></button>{expanded?.current_revision?.final_asset && <img src={expanded.current_revision.final_asset.content_url} alt={`소재 ${expanded.slot} 원본 이미지`} />}</dialog>
  </>;
}

function CreativeCard({ preparation, draft, selected, disabled, onSelect, onExpand, onEdit, onRegenerate }: { preparation: SeedPreparation; draft: SeedDraft; selected: boolean; disabled: boolean; onSelect: () => void; onExpand: () => void; onEdit: () => void; onRegenerate: (scope: "copy" | "image" | "concept") => void }) {
  const revision = draft.current_revision;
  return <article className={`seed-creative-card ${selected ? "selected" : ""}`}>
    <div className="seed-creative-card-top"><span>소재 {draft.slot}</span><label><input type="checkbox" aria-label={`소재 ${draft.slot} 선택`} checked={selected} disabled={!draft.selectable || disabled} onChange={onSelect} /><span>{selected ? "선택됨" : "선택"}</span></label></div>
    {revision?.final_asset ? <button className="seed-creative-image" onClick={onExpand} aria-label={`소재 ${draft.slot} 원본 이미지 확대`}><img src={`${revision.final_asset.content_url}?variant=thumbnail`} alt={`소재 ${draft.slot}: ${revision.payload.copy?.headline || "광고 이미지"}`} /><Expand aria-hidden="true" /></button> : <div className="seed-creative-placeholder"><LoaderCircle className={disabled ? "spin" : ""} /><span>{draft.unselectable_reason}</span></div>}
    <div className="seed-creative-copy"><span>{revision?.payload.concept_title || "새 방향 준비 중"}</span><h3>{revision?.payload.copy?.headline || "아직 완성된 문구가 없어요"}</h3><p>{revision?.payload.copy?.primary_text || "실패한 슬롯만 다시 생성할 수 있습니다."}</p>{draft.assessment && <p className={`seed-assessment seed-assessment-${draft.assessment.outcome}`}><strong>{assessmentLabel(draft.assessment.outcome)}</strong>{draft.assessment.reason_codes.length > 0 && <span>{draft.assessment.reason_codes.join(" · ")}</span>}</p>}{revision?.payload.copy && <div className="seed-ad-meta"><p>{revision.payload.copy.description}</p><strong>포투런 셀렉트 · 제품 소개</strong><small>{preparation.resolved_product?.name} · {preparation.resolved_product?.provider_name} · {safeHostname(preparation.product_input.url)}</small><span>{revision.payload.copy.cta === "LEARN_MORE" ? "자세히 알아보기" : revision.payload.copy.cta === "SIGN_UP" ? "가입하기" : revision.payload.copy.cta === "SHOP_NOW" ? "구매하기" : revision.payload.copy.cta || "자세히 알아보기"}</span></div>}<dl><div><dt>예상 고객</dt><dd>{revision?.payload.strategy?.audience || preparation.resolved_product?.target_audience}</dd></div><div><dt>핵심 메시지</dt><dd>{revision?.payload.key_message || revision?.payload.strategy?.benefit}</dd></div></dl>{revision?.payload.review_items?.length ? <small>확인 항목 · {revision.payload.review_items.join(" · ")}</small> : null}</div>
    <div className="seed-creative-actions"><button type="button" onClick={onEdit} disabled={disabled || !revision}><Pencil aria-hidden="true" /> 직접 수정</button><button type="button" onClick={() => onRegenerate(revision ? "copy" : "concept")} disabled={disabled}>문구 재생성</button><button type="button" onClick={() => onRegenerate(revision ? "image" : "concept")} disabled={disabled}>이미지 재생성</button><button type="button" onClick={() => onRegenerate("concept")} disabled={disabled}>새 방향</button></div>
  </article>;
}

function relativeTime(value: string) {
  const seconds = Math.max(0, Math.floor((Date.now() - new Date(value).getTime()) / 1000));
  if (seconds < 60) return `${seconds}초 전`;
  if (seconds < 3600) return `${Math.floor(seconds / 60)}분 전`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)}시간 전`;
  return `${Math.floor(seconds / 86400)}일 전`;
}

function difficultyLabel(value?: string) {
  return ({ low: "즉시 사용", medium: "가입·시험", high: "상담·심사", unknown: "확인 필요" } as Record<string, string>)[value ?? ""] ?? "분석 전";
}

function assessmentLabel(outcome: string) {
  return ({ pass: "검사 완료", review_required: "추가 확인 필요", input_required: "정보 보완 필요", block: "사용할 수 없음", retryable_failure: "검사 재시도 필요" } as Record<string, string>)[outcome] ?? "검사 대기";
}

function safeHostname(value: string) {
  try { return new URL(value).hostname; }
  catch { return ""; }
}
