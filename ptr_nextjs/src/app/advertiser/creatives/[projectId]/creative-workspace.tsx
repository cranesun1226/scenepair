"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { ArrowRight, Check, Download, LoaderCircle, Pencil, RefreshCw, Sparkles, X } from "lucide-react";
import { api, ApiError } from "@/lib/api";
import { CreativeDraft, CreativeProject, creativeStatusLabel, getCreativeProject, mutationHeaders } from "@/lib/creatives";

const stageLabels: Record<string, string> = {
  collect: "제품 자료를 확인하고 있어요",
  analyze: "제품의 강점을 분석하고 있어요",
  plan: "광고 방향과 문구를 만들고 있어요",
  image: "광고 이미지를 제작하고 있어요",
  render: "문구와 이미지를 합성하고 있어요",
  validate: "표현과 구성을 확인하고 있어요",
  finalize: "초안을 정리하고 있어요",
};

export function CreativeWorkspace({ projectId }: { projectId: string }) {
  const router = useRouter();
  const [project, setProject] = useState<CreativeProject | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [editing, setEditing] = useState(false);
  const [primaryText, setPrimaryText] = useState("");
  const [headline, setHeadline] = useState("");
  const [description, setDescription] = useState("");
  const [confirmFacts, setConfirmFacts] = useState(false);
  const [confirmRights, setConfirmRights] = useState(false);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try {
      const resolved = await api<{ redirect_to: string }>(`advertiser/work-items/resolve/?kind=project&id=${encodeURIComponent(projectId)}`);
      router.replace(resolved.redirect_to);
    } catch {
      try { setProject(await getCreativeProject(projectId)); setError(""); }
      catch (caught) { setError(caught instanceof Error ? caught.message : "프로젝트를 불러오지 못했어요."); }
    }
  }, [projectId, router]);

  useEffect(() => { void load(); }, [load]);
  useEffect(() => {
    if (!project?.current_run?.next_poll_after_ms) return;
    const timer = window.setTimeout(() => void load(), project.current_run.next_poll_after_ms);
    return () => window.clearTimeout(timer);
  }, [load, project?.current_run?.next_poll_after_ms, project?.current_run?.stage]);

  const drafts = project?.drafts ?? [];
  const selected = useMemo(() => drafts.find(item => item.id === selectedId) ?? null, [drafts, selectedId]);
  useEffect(() => {
    if (!selectedId && drafts[0]) setSelectedId(drafts[0].id);
  }, [drafts, selectedId]);

  function beginEdit(draft: CreativeDraft) {
    const copy = draft.current_revision?.payload.copy;
    setSelectedId(draft.id);
    setPrimaryText(copy?.primary_text ?? "");
    setHeadline(copy?.headline ?? "");
    setDescription(copy?.description ?? "");
    setEditing(true);
    setError("");
  }

  async function saveCopy() {
    if (!project || !selected?.current_revision) return;
    setBusy("edit"); setError("");
    try {
      await api(`advertiser/creative-drafts/${selected.id}/`, {
        method: "PATCH",
        headers: mutationHeaders(undefined, project.lock_version),
        body: { base_revision_id: selected.current_revision.id, copy: { primary_text: primaryText, headline, description } },
      });
      setEditing(false);
      await load();
    } catch (caught) { handleError(caught); }
    finally { setBusy(""); }
  }

  async function regenerate(scope: "copy" | "image" | "concept") {
    if (!selected?.current_revision) return;
    setBusy(scope); setError("");
    try {
      await api(`advertiser/creative-drafts/${selected.id}/regenerate/`, {
        method: "POST",
        headers: mutationHeaders(),
        body: { base_revision_id: selected.current_revision.id, scope, instruction: "" },
        timeout: 30_000,
      });
      await load();
    } catch (caught) { handleError(caught); }
    finally { setBusy(""); }
  }

  async function approve() {
    if (!project || !selected?.current_revision) return;
    setBusy("approve"); setError("");
    try {
      await api(`advertiser/creative-drafts/${selected.id}/approve/`, {
        method: "POST",
        headers: mutationHeaders(undefined, project.lock_version),
        body: { revision_id: selected.current_revision.id, confirm_facts: confirmFacts, confirm_asset_rights: confirmRights },
      });
      await load();
    } catch (caught) { handleError(caught); }
    finally { setBusy(""); }
  }

  async function cancelRun() {
    if (!project?.current_run) return;
    setBusy("cancel");
    try { await api(`advertiser/creative-projects/${project.id}/runs/${project.current_run.id}/cancel/`, { method: "POST", headers: mutationHeaders(), body: {} }); await load(); }
    catch (caught) { handleError(caught); }
    finally { setBusy(""); }
  }

  function handleError(caught: unknown) {
    if (caught instanceof ApiError && caught.code === "REVISION_CONFLICT") {
      setError("다른 화면에서 내용이 변경되었습니다. 최신 버전을 다시 불러왔어요.");
      void load();
      return;
    }
    setError(caught instanceof Error ? caught.message : "요청을 처리하지 못했어요.");
  }

  if (!project && !error) return <p className="loading-message" role="status">광고 소재 프로젝트를 불러오는 중…</p>;
  if (!project) return <div className="notice" role="alert"><p>{error}</p><Link className="text-link" href="/advertiser">내 광고로 돌아가기</Link></div>;
  const run = project.current_run;
  const running = Boolean(run?.next_poll_after_ms);

  return <>
    <div className="creative-breadcrumb"><Link href="/advertiser">내 광고</Link><span aria-hidden="true">/</span><span>AI 광고 소재</span></div>
    <div className="account-heading creative-heading"><div><span className="creative-kicker"><Sparkles aria-hidden="true"/>AI CREATIVE</span><h1>{project.title || "AI 광고 소재"}</h1><p>{project.source_url || "직접 입력한 제품 자료"}</p></div><span className={`status creative-run-status status-${run?.status ?? "pending"}`}>{running && <LoaderCircle className="spin" aria-hidden="true"/>}{creativeStatusLabel(run?.status)}</span></div>
    <ol className="creative-steps" aria-label="광고 소재 제작 단계"><li className="complete"><b><Check aria-hidden="true"/></b><span>제품 입력</span></li><li className="active"><b>2</b><span>초안 검토</span></li><li className={project.latest_approval ? "active" : ""}><b>3</b><span>Meta 등록</span></li></ol>

    {running && <section className="creative-progress" aria-live="polite"><div><LoaderCircle className="spin" aria-hidden="true"/><div><h2>{stageLabels[run?.stage ?? ""] ?? "광고 초안을 만들고 있어요"}</h2><p>준비된 초안 {run?.ready_count ?? 0}/3 · 완료된 초안은 먼저 확인할 수 있어요.</p></div></div><button className="text-link" type="button" onClick={() => void cancelRun()} disabled={busy === "cancel"}>생성 취소</button></section>}
    {run?.status === "needs_input" && <section className="creative-alert"><div><h2>제품 정보가 조금 더 필요해요</h2><p>{run.missing_fields.length ? run.missing_fields.join(", ") : "제품 설명이나 실제 제품 이미지를 추가해주세요."}</p></div><Link className="button small secondary" href={`/advertiser/creatives/new?url=${encodeURIComponent(project.source_url)}`}>자료 보충하기</Link></section>}
    {run?.warnings?.length ? <p className="creative-warning">확인 사항: {run.warnings.join(" · ")}</p> : null}

    {drafts.length > 0 ? <div className="creative-review-layout">
      <section className="creative-draft-section" aria-labelledby="draft-heading"><div className="section-heading"><div><h2 id="draft-heading">AI 광고 초안</h2><p>마음에 드는 한 가지를 선택해 문구를 다듬고 승인하세요.</p></div><span>{drafts.length}개 준비됨</span></div>
        <div className="creative-draft-grid">{drafts.map(draft => {
          const revision = draft.current_revision;
          const copy = revision?.payload.copy;
          const chosen = selected?.id === draft.id;
          return <article key={draft.id} className={`creative-draft-card ${chosen ? "selected" : ""}`}>
            <button className="creative-card-select" type="button" onClick={() => setSelectedId(draft.id)} aria-pressed={chosen} aria-label={`광고 소재 ${draft.slot} 선택`}><span>{chosen ? <Check aria-hidden="true"/> : draft.slot}</span></button>
            {revision?.final_asset ? <img src={`${revision.final_asset.content_url}?variant=thumbnail`} alt={`광고 소재 ${draft.slot}: ${copy?.headline ?? "AI 생성 이미지"}`}/> : <div className="creative-image-placeholder"><LoaderCircle className={running ? "spin" : ""} aria-hidden="true"/><span>이미지 준비 중</span></div>}
            <div className="creative-card-copy"><span>{draft.concept_type.replaceAll("_", " ")}</span><h3>{copy?.headline || `광고 소재 ${draft.slot}`}</h3><p>{copy?.primary_text || "문구를 준비하고 있어요."}</p></div>
            <button className="quiet-button full" type="button" onClick={() => beginEdit(draft)} disabled={!revision || running}><Pencil aria-hidden="true"/>문구 수정</button>
          </article>;
        })}</div>
      </section>
      <aside className="creative-selection-panel">
        <div className="section-heading"><div><h2>선택한 소재</h2><p>최종 문구와 이미지 사용 권리를 확인해주세요.</p></div></div>
        {selected?.current_revision ? <><div className="creative-summary"><span>소재 {selected.slot} · revision {selected.current_revision.number}</span><h3>{selected.current_revision.payload.copy?.headline || "제목 없음"}</h3><p>{selected.current_revision.payload.copy?.primary_text || "본문 없음"}</p></div>
          <div className="creative-quick-actions"><button className="quiet-button" type="button" onClick={() => beginEdit(selected)}><Pencil aria-hidden="true"/>문구 수정</button><button className="quiet-button" type="button" onClick={() => void regenerate("image")} disabled={Boolean(busy) || running}><RefreshCw aria-hidden="true"/>이미지 재생성</button><button className="quiet-button" type="button" onClick={() => void regenerate("concept")} disabled={Boolean(busy) || running}><Sparkles aria-hidden="true"/>새 방향</button></div>
          <div className="creative-approval-checks"><label><input type="checkbox" checked={confirmFacts} onChange={event => setConfirmFacts(event.target.checked)}/><span>제품 정보와 광고 문구의 사실 관계를 확인했습니다.</span></label><label><input type="checkbox" checked={confirmRights} onChange={event => setConfirmRights(event.target.checked)}/><span>이미지와 자료를 광고에 사용할 권리를 확인했습니다.</span></label></div>
          {project.latest_approval?.revision_id === selected.current_revision.id ? <Link className="button full" href={`/advertiser/creatives/${project.id}/registration`}>등록 단계로 이동 <ArrowRight aria-hidden="true"/></Link> : <button className="button full" type="button" onClick={() => void approve()} disabled={!confirmFacts || !confirmRights || Boolean(busy) || running}>{busy === "approve" ? <>승인 중 <LoaderCircle className="spin" aria-hidden="true"/></> : <>이 소재 승인하기 <ArrowRight aria-hidden="true"/></>}</button>}
        </> : <p className="muted">선택할 수 있는 초안을 준비하고 있어요.</p>}
      </aside>
    </div> : !running && <div className="account-empty"><Sparkles aria-hidden="true"/><h2>완성된 초안이 아직 없어요</h2><p>{run?.error_code ? `오류 코드: ${run.error_code}` : "자료를 보충하거나 다시 생성을 시작해주세요."}</p><Link className="button secondary" href="/advertiser/creatives/new">새 프로젝트 만들기</Link></div>}
    {error && <p className="error creative-page-error" role="alert">{error}</p>}

    {editing && selected?.current_revision && <div className="creative-modal-backdrop" role="presentation" onMouseDown={event => { if (event.target === event.currentTarget) setEditing(false); }}><section className="creative-modal" role="dialog" aria-modal="true" aria-labelledby="edit-heading"><div className="creative-modal-heading"><div><h2 id="edit-heading">광고 문구 수정</h2><p>이미지는 유지하고 Meta 광고 문구만 새 revision으로 저장합니다.</p></div><button type="button" onClick={() => setEditing(false)} aria-label="닫기"><X aria-hidden="true"/></button></div><div className="field"><label htmlFor="edit-headline">제목</label><input id="edit-headline" value={headline} maxLength={60} onChange={event => setHeadline(event.target.value)}/><small>{headline.length}/60</small></div><div className="field"><label htmlFor="edit-primary">본문</label><textarea id="edit-primary" value={primaryText} maxLength={500} rows={5} onChange={event => setPrimaryText(event.target.value)}/><small>{primaryText.length}/500</small></div><div className="field"><label htmlFor="edit-description">설명</label><input id="edit-description" value={description} maxLength={100} onChange={event => setDescription(event.target.value)}/><small>{description.length}/100</small></div><div className="creative-modal-actions"><button className="button secondary" type="button" onClick={() => setEditing(false)}>취소</button><button className="button" type="button" onClick={() => void saveCopy()} disabled={busy === "edit"}>{busy === "edit" ? "저장 중…" : "새 버전 저장"}</button></div></section></div>}
  </>;
}
