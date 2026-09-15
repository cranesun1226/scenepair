"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { message, number, timestamp } from "@/lib/creator-api";
import { matchingApi, type BusinessSession, type Campaign, type MatchingNotification, type Offer } from "@/lib/matching-api";
import { RoleEntry } from "./role-entry";
import { BusinessHome } from "./business-home";
import { AccountContact } from "./account-contact";
import { NotificationBell, OfferList } from "./matching-shared";
import { Badge, CAMPAIGN_TONES, ConfirmDialog, FileField, Select, Tabs } from "./ui";
const CAMPAIGN_FALLBACK: Record<string, string> = { DRAFT: "초안을 저장했습니다.", NEEDS_INFO: "조건 보완이 필요합니다. 내용을 수정해 다시 접수해 주세요.", AGREED: "최종 조건이 확정되었습니다. 계약과 지급은 외부에서 진행합니다.", CLOSED: "종료된 요청입니다.", COMPLETED: "완료된 협업입니다." };

type CampaignDraft = Omit<Campaign, "id" | "status" | "status_label" | "public_note" | "next_update_at" | "created_at">;
const emptyDraft: CampaignDraft = { title: "", brand: "", product_url: "", category: "", objective: "", audience: "", budget_min: 0, budget_max: 0, format: "YouTube 롱폼 PPL", schedule: "", deliverables: "", rights: "해당 YouTube 영상 게시만 허용. 2차 활용·광고 집행은 별도 협의", revisions: 1 };

export function BusinessApp({ notice }: { notice?: string }) {
  const [session, setSession] = useState<BusinessSession>();
  const [tab, setTab] = useState("home");
  const [campaigns, setCampaigns] = useState<Campaign[]>([]);
  const [offers, setOffers] = useState<Offer[]>([]);
  const [notifications, setNotifications] = useState<MatchingNotification[]>([]);
  const [bellOpen, setBellOpen] = useState(false);
  const [error, setError] = useState(notice ? message(notice) : "");
  const [success, setSuccess] = useState("");
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [name, setName] = useState("");
  const [website, setWebsite] = useState("");
  const [representative, setRepresentative] = useState("");
  const [email, setEmail] = useState("");
  const [verificationToken, setVerificationToken] = useState("");
  const [draft, setDraft] = useState<CampaignDraft>(emptyDraft);
  const [editing, setEditing] = useState<string>();
  const [composing, setComposing] = useState(false);
  const [closing, setClosing] = useState<Campaign>();
  const uploadRef = useRef<HTMLFormElement>(null);

  async function reload(signal?: AbortSignal) {
    const me = await matchingApi<BusinessSession>("business/auth/me/", undefined, undefined, signal);
    if (signal?.aborted) return;
    setSession(me);
    if (me.user) {
      const [requests, proposals, alerts] = await Promise.all([
        matchingApi<{ campaigns: Campaign[] }>("business/campaigns/", undefined, undefined, signal),
        matchingApi<{ offers: Offer[] }>("business/offers/", undefined, undefined, signal),
        matchingApi<{ notifications: MatchingNotification[] }>("business/notifications/", undefined, undefined, signal),
      ]);
      if (!signal?.aborted) { setCampaigns(requests.campaigns); setOffers(proposals.offers); setNotifications(alerts.notifications); }
    }
  }

  useEffect(() => {
    const controller = new AbortController();
    const params = new URLSearchParams(window.location.search);
    if (params.has("verify_contact") || params.has("verify_email")) setTab("profile");
    const fragment = new URLSearchParams(window.location.search).has("verify_email") ? window.location.hash.slice(1) : "";
    const token = fragment || sessionStorage.getItem("porturun_company_proof") || "";
    if (token) { setTab("profile"); setVerificationToken(token); sessionStorage.setItem("porturun_company_proof", token); window.history.replaceState(null, "", "/?verify_email=1"); }
    void reload(controller.signal).catch(e => { if (!controller.signal.aborted) setError(e.message); }).finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, []);

  useEffect(() => {
    if (!session?.business) return;
    setName(session.business.name); setWebsite(session.business.website); setRepresentative(session.business.representative);
    setEmail(session.business.corporate_email || session.business.login_email);
  }, [session]);

  async function act(path: string, data: unknown, result: string) {
    if (!session) return;
    setBusy(true); setError(""); setSuccess("");
    try { await matchingApi(`business/${path}`, session.csrf_token, data); await reload(); setSuccess(result); return true; }
    catch (e) { setError((e as Error).message); return false; }
    finally { setBusy(false); }
  }

  async function saveRequest(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!session) return;
    const submitter = (event.nativeEvent as SubmitEvent).submitter as HTMLButtonElement | null;
    const submit = submitter?.value === "submit";
    setBusy(true); setError(""); setSuccess("");
    try {
      await matchingApi(`business/campaigns/${editing ? `${editing}/` : ""}save/`, session.csrf_token, { ...draft, submit });
      await reload(); setDraft(emptyDraft); setEditing(undefined); setComposing(false); setTab("requests"); setSuccess(submit ? "매칭 요청을 접수했습니다. 포투런이 조건을 검토한 뒤 안내드립니다." : "요청 초안을 저장했습니다.");
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  async function upload(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    if (!session) return;
    setBusy(true); setError(""); setSuccess("");
    try { await matchingApi("business/verification/documents/", session.csrf_token, form); await reload(); uploadRef.current?.reset(); setSuccess("자료가 접수되었습니다. 검수 후 결과 또는 보완 요청을 안내드립니다."); }
    catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  function openCompose(campaign?: Campaign) {
    setEditing(campaign?.id); setDraft(campaign ? { title: campaign.title, brand: campaign.brand, product_url: campaign.product_url, category: campaign.category, objective: campaign.objective, audience: campaign.audience, budget_min: campaign.budget_min, budget_max: campaign.budget_max, format: campaign.format, schedule: campaign.schedule, deliverables: campaign.deliverables, rights: campaign.rights, revisions: campaign.revisions } : emptyDraft);
    setComposing(true); setTab("requests"); setError(""); setSuccess("");
  }

  function openNotification(target: string) {
    setBellOpen(false); setError(""); setSuccess("");
    setTab(["requests", "offers", "profile", "home"].includes(target) ? target : "home");
  }

  const business = session?.business;
  return <main id="main" className={`business-page${session && !session.user ? " business-page--entry" : ""}`}>
    {error ? <div role="alert" className="notice">{error}</div> : null}{success ? <div role="status" className="success-notice">{success}</div> : null}
    {loading ? <p role="status" className="loading">광고 협업을 준비하고 있습니다…</p> : !session?.user ? <RoleEntry csrf={session?.csrf_token || ""} configured={!!session?.oauth_configured} business /> : <>
      <div className="dashboard-heading"><div><h1>내 광고 협업</h1><p>{business?.name || session.user.name} · 섭외와 조건 협의를 한곳에서</p></div>
        <div className="heading-actions">
          <NotificationBell items={notifications} busy={busy} open={bellOpen} onOpenChange={setBellOpen} onRead={async id => { await act(`notifications/${id}/read/`, {}, ""); }} onOpen={item => openNotification(item.target)} />
          <button className="button quiet" disabled={busy} onClick={async () => { await act("auth/logout/", {}, ""); window.location.assign("/"); }}>로그아웃</button>
        </div>
      </div>
      <Tabs className="business-tabs" label="기업 메뉴" value={tab} onChange={key => { setTab(key); setError(""); setSuccess(""); if (key !== "requests") setComposing(false); }} items={[{ key: "home", label: "홈" }, { key: "requests", label: "요청" }, { key: "offers", label: "후보·협의" }, { key: "profile", label: "기업 정보" }]} />
      {tab === "home" ? <BusinessHome campaigns={campaigns} offers={offers} onNew={() => openCompose()} onOpen={(campaign, action) => { if (action.compose) openCompose(campaign); else setTab(action.tab); }} /> : null}
      {verificationToken ? <section className="setup-notice"><p>요청한 회사 이메일의 인증 링크를 확인합니다.</p><button className="button primary" disabled={busy} onClick={async () => { const ok = await act("verification/email/confirm/", { token: verificationToken }, "회사 이메일 확인이 완료되었습니다."); if (ok) { setVerificationToken(""); sessionStorage.removeItem("porturun_company_proof"); window.history.replaceState(null, "", "/"); } }}>회사 이메일 인증 완료하기</button></section> : null}
      {tab === "profile" && business ? <section className="matching-section"><div className="card-heading"><h2>기업 정보와 인증</h2><Badge tone={business.verified ? "success" : "warn"}>{business.status_label}</Badge></div><p className="section-description">회사 도메인 이메일을 확인하거나, 회사 이메일이 없다면 증빙자료를 제출해 주세요. 인증은 거래 이행이나 지급 능력을 보증하지 않습니다.</p>
        <form className="matching-form profile-form" onSubmit={e => { e.preventDefault(); void act("profile/", { name, website, representative }, "기업 정보를 저장했습니다. 정보가 변경되면 다시 인증해 주세요."); }}><div className="form-grid"><label>기업명<input required maxLength={120} value={name} onChange={e => setName(e.target.value)} /></label><label>담당자 이름<input required maxLength={80} value={representative} onChange={e => setRepresentative(e.target.value)} /></label><label className="full-width">기업 사이트 URL<input type="url" required value={website} onChange={e => setWebsite(e.target.value)} placeholder="https://company.co.kr" /></label></div><button className="button primary" disabled={busy} type="submit">기업 정보 저장</button></form>
        <AccountContact csrf={session.csrf_token} onSaved={reload} />
        <div className="verification-grid"><section className="matching-card"><h3>회사 이메일로 인증</h3><p>기업 사이트와 같은 도메인의 이메일을 사용해 주세요. 메일 제공업체와 관계없이 해당 주소로 받은 인증 링크를 확인합니다.</p><form className="matching-form" onSubmit={e => { e.preventDefault(); void act("verification/email/", { email }, "인증 메일을 보냈습니다. 요청한 계정으로 로그인한 브라우저에서 링크를 열어주세요."); }}><label>회사 이메일<input type="email" required maxLength={254} value={email} onChange={e => setEmail(e.target.value)} /></label><button className="button quiet" disabled={busy || !business.name} type="submit">회사 이메일 확인</button></form></section><section className="matching-card"><h3>회사 이메일이 없나요?</h3><p>재직증명서, 사업자등록증 또는 기업과 담당자의 관계를 확인할 수 있는 자료를 제출해 주세요. 검수 후 연락드리겠습니다.</p><p className="small-muted">주민등록번호·개인 주소 등 불필요한 개인정보는 가려주세요. PDF·PNG·JPG, 파일당 5MB 이하, 최대 3개. 자료는 운영자만 열람하며 검수 처리 후 30일이 지나면 삭제합니다.</p><form ref={uploadRef} className="matching-form" onSubmit={upload}><div className="matching-label"><span>인증자료 첨부</span><FileField name="document" accept=".pdf,.png,.jpg,.jpeg" required /></div><label className="consent"><input type="checkbox" className="check" name="consent" value="yes" required /><span>기업 인증 검수를 위한 자료 처리에 동의합니다.</span></label><button className="button quiet" disabled={busy || !business.name} type="submit">자료 제출·검수 요청</button></form>{business.documents.map(document => <div className="document-row" key={document.id}><span>{document.filename} · {timestamp(document.uploaded_at)}</span><button className="button quiet" disabled={busy} onClick={() => void act(`verification/documents/${document.id}/delete/`, {}, "자료를 삭제했습니다.")}>삭제</button></div>)}</section></div>{business.review_note ? <p className="setup-notice preserve-text">{business.review_note}</p> : null}
      </section> : null}
      {tab === "requests" ? composing ? <section className="matching-section"><h2>{editing ? "매칭 요청 수정" : "새 매칭 요청"}</h2><p className="section-description">실제 집행할 예산과 일정을 알려주세요. 포투런이 조건을 확인한 뒤 유튜버를 섭외합니다.</p>{!business?.verified ? <p className="setup-notice">기업 인증 완료 후 접수할 수 있습니다. 먼저 초안을 저장할 수 있습니다. <button className="inline-action" onClick={() => setTab("profile")}>기업 인증하기</button></p> : null}<form className="matching-form campaign-form" onSubmit={saveRequest}>
        <fieldset className="form-section"><legend>기본 정보</legend><div className="form-grid">{[["title", "요청 제목"], ["brand", "브랜드·제품"], ["category", "업종"]].map(([key, label]) => <label key={key}>{label}<input required maxLength={key === "category" ? 80 : 120} value={String(draft[key as keyof CampaignDraft])} onChange={e => setDraft(previous => ({ ...previous, [key]: e.target.value }))} /></label>)}<label className="full-width">제품 URL (선택)<input type="url" value={draft.product_url} onChange={e => setDraft(p => ({ ...p, product_url: e.target.value }))} placeholder="https://" /></label></div></fieldset>
        <fieldset className="form-section"><legend>목표·시청자·일정</legend><div className="form-grid"><label>캠페인 목표<input required maxLength={300} value={draft.objective} onChange={e => setDraft(p => ({ ...p, objective: e.target.value }))} /></label><label>목표 시청자<input required maxLength={300} value={draft.audience} onChange={e => setDraft(p => ({ ...p, audience: e.target.value }))} /></label><label className="full-width">희망 일정<input required maxLength={300} value={draft.schedule} onChange={e => setDraft(p => ({ ...p, schedule: e.target.value }))} placeholder="예: 11월 5일~12일 촬영, 11월 20일 게시" /></label></div></fieldset>
        <fieldset className="form-section"><legend>예산·형식</legend><div className="form-grid"><label>최소 총예산(원)<input type="number" min="1" required value={draft.budget_min || ""} onChange={e => setDraft(p => ({ ...p, budget_min: Number(e.target.value) }))} /></label><label>최대 총예산(원)<input type="number" min={draft.budget_min || 1} required value={draft.budget_max || ""} onChange={e => setDraft(p => ({ ...p, budget_max: Number(e.target.value) }))} /></label><Select id="campaign-format" label="콘텐츠 형식" value={draft.format} onChange={value => setDraft(p => ({ ...p, format: value }))} options={[{ value: "YouTube 롱폼 PPL", label: "YouTube 롱폼 PPL" }, { value: "YouTube Shorts", label: "YouTube Shorts" }, { value: "별도 협의", label: "별도 협의" }]} /><label>검수·수정 횟수<input type="number" min="0" max="20" required value={draft.revisions} onChange={e => setDraft(p => ({ ...p, revisions: Number(e.target.value) }))} /></label></div><p className="small-muted">포투런 이용료는 무료입니다. 광고 보수·제품 제공·촬영 등 필요한 비용을 포함한 총예산을 입력해 주세요. 계약과 지급은 외부에서 진행합니다.</p></fieldset>
        <fieldset className="form-section"><legend>산출물·권리</legend><div className="form-grid"><label className="full-width">산출물·필수 메시지<textarea required maxLength={5000} value={draft.deliverables} onChange={e => setDraft(p => ({ ...p, deliverables: e.target.value }))} placeholder="영상 수, PPL 분량, 필수 메시지와 금지 표현 등" /></label><label className="full-width">콘텐츠 활용 권리·경쟁사 제한<textarea required maxLength={5000} value={draft.rights} onChange={e => setDraft(p => ({ ...p, rights: e.target.value }))} /></label></div></fieldset>
        <div className="form-actions"><button className="button quiet" type="submit" name="action" value="draft" formNoValidate disabled={busy}>초안 저장</button><button className="button primary" type="submit" name="action" value="submit" disabled={busy || !business?.verified}>매칭 요청 접수</button>{editing ? <button className="button quiet" type="button" onClick={() => openCompose()}>새 요청 작성</button> : null}<button className="button quiet" type="button" onClick={() => { setComposing(false); setEditing(undefined); setDraft(emptyDraft); }}>목록으로</button></div></form></section> : <section className="matching-section"><div className="card-heading"><h2>요청 현황</h2><button className="button primary" onClick={() => openCompose()}>새 요청</button></div>{campaigns.length ? <div className="card-list">{campaigns.map(campaign => <article className="matching-card" key={campaign.id}><div className="card-heading"><h3>{campaign.title || "제목 없는 요청"}</h3><Badge tone={CAMPAIGN_TONES[campaign.status] || "neutral"}>{campaign.status_label}</Badge></div><p>{[campaign.brand, campaign.budget_min || campaign.budget_max ? `${number(campaign.budget_min)}~${number(campaign.budget_max)}원` : "", campaign.schedule].filter(Boolean).join(" · ")}</p><p className="preserve-text">{campaign.public_note || CAMPAIGN_FALLBACK[campaign.status] || "포투런이 조건을 확인하고 있습니다."}</p>{campaign.next_update_at ? <p className="small-muted">다음 안내: {timestamp(campaign.next_update_at)}</p> : null}<div className="form-actions">{["DRAFT", "NEEDS_INFO"].includes(campaign.status) ? <button className="button primary" onClick={() => openCompose(campaign)}>수정·접수하기</button> : null}{!["CLOSED", "COMPLETED", "AGREED"].includes(campaign.status) ? <button className="button danger" disabled={busy} onClick={() => setClosing(campaign)}>요청 종료</button> : null}</div></article>)}</div> : <div className="empty-report"><p>등록한 매칭 요청이 없습니다. 예산과 일정을 입력해 첫 요청을 시작해 주세요.</p><button className="button primary" onClick={() => openCompose()}>매칭 요청 작성</button></div>}</section> : null}
      {tab === "offers" ? <OfferList offers={offers} side="business" csrf={session.csrf_token} reload={reload} setError={setError} /> : null}
      <ConfirmDialog open={!!closing} danger busy={busy} title="이 요청을 종료할까요?" description="진행 중인 섭외 제안도 함께 종료됩니다. 종료 후에는 다시 열 수 없습니다." confirmLabel="요청 종료" onCancel={() => setClosing(undefined)} onConfirm={() => { const target = closing; setClosing(undefined); if (target) void act(`campaigns/${target.id}/close/`, {}, "요청을 종료했습니다."); }} />
    </>}
  </main>;
}
