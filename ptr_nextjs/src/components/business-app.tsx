"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { message, timestamp } from "@/lib/creator-api";
import { matchingApi, type Business, type BusinessSession, type Campaign, type MatchingNotification, type Offer } from "@/lib/matching-api";
import {
  AUDIENCE_AGES,
  AUDIENCE_GENDERS,
  CAMPAIGN_OBJECTIVES,
  CATEGORIES,
  COMPETITOR_LIMIT,
  CONTENT_FORMATS,
  REVISIONS,
  SECONDARY_USE,
  composeAudience,
  composeRights,
  composeSchedule,
  parseAudience,
  parseRights,
  parseSchedule,
  splitList,
} from "@/lib/matching-options";
import { CONSOLE_DEFAULT_TAB } from "@/lib/console-nav";
import { RoleEntry } from "./role-entry";
import { APP_TAB_KEYS, AppShell, SessionLoading, SettingsGroups } from "./app-shell";
import { BusinessOverview } from "./overview";
import { CreatorDiscovery } from "./creator-discovery";
import { CollaborationWorkspace } from "./collaboration-workspace";
import { Badge, ConfirmDialog, FileField, LoadingBlock, Segmented, Select, LegalNotice } from "./ui";

import { notifyThreadChange, useUrlTab } from "./use-url-tab";
import { PostHogSync } from "./posthog-sync";

type DraftState = {
  brand: string; productUrl: string; category: string; objective: string;
  audienceAges: string[]; audienceGender: string;
  scheduleType: string; scheduleDate: string; scheduleFrom: string; scheduleUntil: string;
  budgetMin: string; budgetMax: string; format: string; revisions: number;
  deliverables: string; rightsUse: string; rightsCompetitor: string;
  legacy: string[];
};

const emptyDraft: DraftState = {
  brand: "", productUrl: "", category: "", objective: "",
  audienceAges: [], audienceGender: "무관",
  scheduleType: "", scheduleDate: "", scheduleFrom: "", scheduleUntil: "",
  budgetMin: "", budgetMax: "", format: "", revisions: 1,
  deliverables: "", rightsUse: "없음", rightsCompetitor: "없음",
  legacy: [],
};

const FORMAT_VALUES = CONTENT_FORMATS.map(option => option.value);

function toDraft(campaign: Campaign): DraftState {
  const audience = parseAudience(campaign.audience);
  const schedule = parseSchedule(campaign.schedule);
  const rights = parseRights(campaign.rights);
  const format = splitList(campaign.format)[0] || "";
  const legacy = [audience.legacy, schedule.legacy, rights.legacy, FORMAT_VALUES.includes(format) ? "" : campaign.format].filter((item): item is string => !!item);
  return {
    brand: campaign.brand, productUrl: campaign.product_url,
    category: CATEGORIES.includes(campaign.category) ? campaign.category : "",
    objective: CAMPAIGN_OBJECTIVES.includes(campaign.objective) ? campaign.objective : "",
    audienceAges: audience.ages, audienceGender: audience.gender,
    scheduleType: schedule.type, scheduleDate: schedule.date, scheduleFrom: schedule.from, scheduleUntil: schedule.until,
    budgetMin: campaign.budget_min ? String(campaign.budget_min) : "",
    budgetMax: campaign.budget_max ? String(campaign.budget_max) : "",
    format: FORMAT_VALUES.includes(format) ? format : "",
    revisions: campaign.revisions,
    deliverables: campaign.deliverables,
    rightsUse: SECONDARY_USE.includes(rights.use) ? rights.use : "협의",
    rightsCompetitor: COMPETITOR_LIMIT.includes(rights.competitor) ? rights.competitor : "없음",
    legacy,
  };
}

function draftPayload(draft: DraftState) {
  return {
    brand: draft.brand,
    product_url: draft.productUrl,
    category: draft.category,
    objective: draft.objective,
    audience: composeAudience({ ages: draft.audienceAges, gender: draft.audienceGender }),
    budget_min: Number(draft.budgetMin) || 0,
    budget_max: Number(draft.budgetMax) || 0,
    format: draft.format,
    schedule: composeSchedule({ type: draft.scheduleType, date: draft.scheduleDate, from: draft.scheduleFrom, until: draft.scheduleUntil }),
    deliverables: draft.deliverables,
    rights: composeRights({ use: draft.rightsUse, competitor: draft.rightsCompetitor }),
    revisions: draft.revisions,
  };
}

export function BusinessApp({ notice, mainSiteUrl, initialSession }: { notice?: string; mainSiteUrl: string; initialSession?: BusinessSession }) {
  const [session, setSession] = useState<BusinessSession | undefined>(initialSession);
  const [tab, setTab] = useUrlTab("tab", APP_TAB_KEYS.business, CONSOLE_DEFAULT_TAB);
  const [step, setStep] = useState(0);
  const [campaigns, setCampaigns] = useState<Campaign[]>([]);
  const [offers, setOffers] = useState<Offer[]>([]);
  const [notifications, setNotifications] = useState<MatchingNotification[]>([]);
  const [bellOpen, setBellOpen] = useState(false);
  const [error, setError] = useState(notice ? message(notice) : "");
  const [success, setSuccess] = useState("");
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [workspaceReady, setWorkspaceReady] = useState(false);
  const [name, setName] = useState("");
  const [website, setWebsite] = useState("");
  const [representative, setRepresentative] = useState("");
  const [email, setEmail] = useState("");
  const [verificationToken, setVerificationToken] = useState("");
  const [draft, setDraft] = useState<DraftState>(emptyDraft);
  const [editing, setEditing] = useState<string>();
  const [composing, setComposing] = useState(false);
  const [closing, setClosing] = useState<Campaign>();
  const [composeReturn, setComposeReturn] = useState<"creators" | null>(null);
  const [lastCampaignId, setLastCampaignId] = useState("");
  const uploadRef = useRef<HTMLFormElement>(null);

  useEffect(() => { if (tab !== "workspace") setComposing(false); }, [tab]);

  async function reload(signal?: AbortSignal, knownSession?: BusinessSession) {
    const me = knownSession || await matchingApi<BusinessSession>("business/auth/me/", undefined, undefined, signal);
    if (signal?.aborted) return;
    if (!knownSession) setSession(me);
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
    const fragment = new URLSearchParams(window.location.search).has("verify_email") ? window.location.hash.slice(1) : "";
    const token = fragment || sessionStorage.getItem("porturun_company_proof") || "";
    if (token) { setVerificationToken(token); sessionStorage.setItem("porturun_company_proof", token); window.history.replaceState(null, "", "/?verify_email=1"); }
    void reload(controller.signal, initialSession).catch(e => { if (!controller.signal.aborted) setError(e.message); }).finally(() => { if (!controller.signal.aborted) { setLoading(false); setWorkspaceReady(true); } });
    return () => controller.abort();
  }, [initialSession]);

  useEffect(() => {
    if (!session?.business) return;
    setName(session.business.name); setWebsite(session.business.website); setRepresentative(session.business.representative);
    setEmail(session.business.corporate_email || session.business.login_email);
  }, [session]);

  async function act(path: string, data: unknown, result: string) {
    if (!session) return false;
    setBusy(true); setError(""); setSuccess("");
    try { await matchingApi(`business/${path}`, session.csrf_token, data); await reload(); setSuccess(result); return true; }
    catch (e) { setError((e as Error).message); return false; }
    finally { setBusy(false); }
  }

  async function logout() {
    if (await act("auth/logout/", {}, "")) window.location.assign("/");
  }

  async function saveBusiness(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    await act("profile/", { name, website, representative }, "기업 정보를 저장했습니다. 정보가 변경되면 다시 인증해 주세요.");
  }

  async function saveRequest(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!session) return;
    const submitter = (event.nativeEvent as SubmitEvent).submitter as HTMLButtonElement | null;
    const submit = submitter?.value === "submit";
    setBusy(true); setError(""); setSuccess("");
    try {
      const saved = await matchingApi<{ campaign: Campaign }>(`business/campaigns/${editing ? `${editing}/` : ""}save/`, session.csrf_token, { ...draftPayload(draft), submit });
      // 섭외 탭에서 시작한 의뢰는 접수 후 섭외로 복귀해 바로 제안으로 잇는다.
      const backToCreators = composeReturn === "creators" && submit;
      const url = new URL(window.location.href);
      if (backToCreators) { url.searchParams.delete("thread"); setLastCampaignId(saved.campaign.id); }
      else url.searchParams.set("thread", `campaign:${saved.campaign.id}`);
      window.history.replaceState(null, "", url); notifyThreadChange();
      await reload(); setDraft(emptyDraft); setEditing(undefined); setComposing(false); setComposeReturn(null);
      if (backToCreators) { setTab("creators"); setSuccess("캠페인을 공개했습니다. 제안할 크리에이터를 선택해 주세요."); }
      else { setTab("workspace"); setSuccess(submit ? (saved.campaign.mode === "DIRECT" ? "캠페인을 공개했습니다. 지원이 도착하면 검토해 주세요." : "매칭 요청을 접수했습니다. 포투런 상담방에서 진행 안내를 확인하세요.") : "요청 초안을 저장했습니다."); }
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

  async function toggleEmail(enabled: boolean) {
    if (!session) return;
    setError("");
    try {
      const result = await matchingApi<{ email_enabled: boolean }>("account/email-notifications/", session.csrf_token, { enabled });
      setSession(previous => previous && { ...previous, contact: { ...previous.contact, email_enabled: result.email_enabled } });
    } catch (e) { setError((e as Error).message); }
  }

  function openCompose(campaign?: Campaign, returnTo: "creators" | null = null) {
    setEditing(campaign?.id); setDraft(campaign ? toDraft(campaign) : emptyDraft);
    setComposing(true); setStep(0); setTab("workspace"); setError(""); setSuccess(""); setComposeReturn(returnTo);
  }

  function openNotification(target: string) {
    setBellOpen(false); setError(""); setSuccess("");
    if (target.startsWith("campaign:") || target.startsWith("offer:")) {
      setComposing(false);
      const url = new URL(window.location.href); url.searchParams.set("thread", target);
      window.history.pushState(null, "", url);
      notifyThreadChange();
    }
    setTab(target === "profile" ? "company" : target === "settings" ? "settings" : "workspace");
  }

  function openThread(id: string) {
    setComposing(false); setError(""); setSuccess("");
    const url = new URL(window.location.href); url.searchParams.set("thread", id);
    window.history.pushState(null, "", url);
    notifyThreadChange();
    setTab("workspace");
  }

  function advanceStep() {
    const invalid = step === 0 ? !draft.brand.trim() || !draft.category
      : step === 1 ? !draft.objective || (draft.scheduleType === "DATE" && !draft.scheduleDate) || (draft.scheduleType === "RANGE" && (!draft.scheduleFrom || !draft.scheduleUntil))
      : step === 2 ? !draft.format || !draft.budgetMin || !draft.budgetMax || Number(draft.budgetMax) < Number(draft.budgetMin)
      : false;
    if (invalid) { setError("현재 단계의 필수 항목을 확인해 주세요."); return; }
    setError(""); setStep(previous => Math.min(3, previous + 1));
  }

  const business = session?.business;
  const editingMode = editing ? campaigns.find(campaign => campaign.id === editing)?.mode || "DIRECT" : "DIRECT";
  const needsInfo = !!business && !(business.name && business.website && business.representative);
  const needsVerification = !!business && !business.verified;
  const onboarding = needsInfo || needsVerification;

  const infoForm = (after: string) => <form className="matching-form profile-form" onSubmit={saveBusiness}><div className="form-grid"><label>기업명<input required maxLength={120} value={name} onChange={e => setName(e.target.value)} /></label><label>담당자 이름<input required maxLength={80} value={representative} onChange={e => setRepresentative(e.target.value)} /></label><label className="full-width">기업 사이트 URL<input type="url" required value={website} onChange={e => setWebsite(e.target.value)} placeholder="https://company.co.kr" /></label></div><button className="button primary" disabled={busy} type="submit">{after}</button></form>;

  const verification = (business: Business) => <div className="verification-grid"><section className="matching-card"><h3>회사 이메일로 인증</h3><p>기업 사이트와 같은 도메인의 이메일을 사용해 주세요. 해당 주소로 받은 인증 링크를 확인합니다.</p><form className="matching-form" onSubmit={e => { e.preventDefault(); void act("verification/email/", { email }, "인증 메일을 보냈습니다. 요청한 계정으로 로그인한 브라우저에서 링크를 열어주세요."); }}><label>회사 이메일<input type="email" required maxLength={254} value={email} onChange={e => setEmail(e.target.value)} /></label><button className="button primary" disabled={busy} type="submit">인증 메일 받기</button></form></section><section className="matching-card"><h3>회사 이메일이 없나요?</h3><p>재직증명서, 사업자등록증 또는 기업과 담당자의 관계를 확인할 수 있는 자료를 제출해 주세요. 검수 후 연락드리겠습니다.</p><p className="small-muted">주민등록번호·개인 주소 등 불필요한 개인정보는 가려주세요. PDF·PNG·JPG, 파일당 5MB 이하, 최대 3개. 자료는 운영자만 열람하며 검수 처리 후 30일이 지나면 삭제합니다.</p><form ref={uploadRef} className="matching-form" onSubmit={upload}><div className="matching-label"><span>인증자료 첨부</span><FileField name="document" accept=".pdf,.png,.jpg,.jpeg" required /></div><p className="action-consent">제출하면 기업 인증 검수를 위한 자료 처리에 동의하는 것으로 처리됩니다.</p><LegalNotice /><button className="button quiet" disabled={busy} type="submit">자료 제출·검수 요청</button></form>{business.documents.map(document => <div className="document-row ph-no-capture" key={document.id}><span>{document.filename} · {timestamp(document.uploaded_at)}</span><button className="button quiet" disabled={busy} onClick={() => void act(`verification/documents/${document.id}/delete/`, {}, "자료를 삭제했습니다.")}>삭제</button></div>)}</section></div>;

  const onboardingPanel = business ? <section className="matching-section onboarding">
    <h2>기업 인증</h2>
    <ol className="step-list">
      <li className={needsInfo ? "current" : "done"}>1. 기업</li>
      <li className={needsVerification ? (needsInfo ? "" : "current") : "done"}>2. 기업 인증</li>
      <li>3. 요청 작성</li>
    </ol>
    {needsInfo ? <>
      <p className="section-description">요청할 기업의 정보를 알려주세요. 저장하면 인증 단계로 이어집니다.</p>
      {infoForm("저장하고 계속하기")}
    </> : <>
      {business.review_note ? <p className="setup-notice">{business.review_note}</p> : null}
      {verification(business)}
      <p className="section-description">기업 정보가 바뀌었다면 <button className="inline-action" onClick={() => setTab("company")}>기업에서 수정</button>할 수 있습니다.</p>
    </>}
  </section> : null;

  const campaignForm = <form className="matching-form campaign-form" onSubmit={saveRequest}>
    <div className="request-step-heading"><p>새 의뢰 · {step + 1}/4</p><div className="request-step-track"><span style={{ width: `${(step + 1) * 25}%` }} /></div></div>
    {draft.legacy.length ? <p className="small-muted">이전 입력값은 새 선택지로 다시 선택해 주세요: {draft.legacy.join(" · ")}</p> : null}
    <fieldset className="form-section" hidden={step !== 0} disabled={step !== 0}><legend>기본 정보</legend><div className="form-grid">
      <label>브랜드·제품<input required maxLength={120} value={draft.brand} onChange={e => setDraft(p => ({ ...p, brand: e.target.value }))} placeholder="예: 슬립웰 베개" /></label>
      <Select id="campaign-category" label="업종" value={draft.category} onChange={category => setDraft(p => ({ ...p, category }))} options={CATEGORIES.map(value => ({ value, label: value }))} placeholder="업종 선택" />
      <label className="full-width">제품 URL (선택)<input type="url" value={draft.productUrl} onChange={e => setDraft(p => ({ ...p, productUrl: e.target.value }))} placeholder="https://" /></label>
    </div></fieldset>
    <fieldset className="form-section" hidden={step !== 1} disabled={step !== 1}><legend>목표·시청자·일정</legend>
      <div className="form-grid">
        <Select id="campaign-objective" label="캠페인 목표" value={draft.objective} onChange={objective => setDraft(p => ({ ...p, objective }))} options={CAMPAIGN_OBJECTIVES.map(value => ({ value, label: value }))} placeholder="목표 선택" />
        <div className="chip-field"><span className="chip-label">목표 시청자 연령대</span><div className="chip-group">{AUDIENCE_AGES.map(age => <button key={age} type="button" className={draft.audienceAges.includes(age) ? "chip active" : "chip"} aria-pressed={draft.audienceAges.includes(age)} onClick={() => setDraft(p => ({ ...p, audienceAges: p.audienceAges.includes(age) ? p.audienceAges.filter(a => a !== age) : [...p.audienceAges, age] }))}>{age}</button>)}</div></div>
        <Segmented label="목표 시청자 성별" options={AUDIENCE_GENDERS.map(value => ({ value, label: value }))} value={draft.audienceGender} onChange={gender => setDraft(p => ({ ...p, audienceGender: gender }))} />
        <div className="chip-field">
          <Segmented label="희망 일정" options={[{ value: "DATE", label: "게시 희망일" }, { value: "RANGE", label: "기간 지정" }, { value: "FLEXIBLE", label: "협의" }]} value={draft.scheduleType} onChange={type => setDraft(p => ({ ...p, scheduleType: type }))} />
          {draft.scheduleType === "DATE" ? <input type="date" aria-label="게시 희망일" value={draft.scheduleDate} onChange={e => setDraft(p => ({ ...p, scheduleDate: e.target.value }))} /> : null}
          {draft.scheduleType === "RANGE" ? <div className="range-inputs"><input type="date" aria-label="희망 시작일" value={draft.scheduleFrom} onChange={e => setDraft(p => ({ ...p, scheduleFrom: e.target.value }))} /><span className="range-sep">~</span><input type="date" aria-label="희망 종료일" value={draft.scheduleUntil} onChange={e => setDraft(p => ({ ...p, scheduleUntil: e.target.value }))} /></div> : null}
        </div>
      </div>
      <p className="small-muted">연령대를 선택하지 않으면 시청자는 상관 없음으로 처리됩니다.</p>
    </fieldset>
    <fieldset className="form-section" hidden={step !== 2} disabled={step !== 2}><legend>예산·형식</legend><div className="form-grid">
      <div className="chip-field"><span className="chip-label">총예산 범위 (필수)</span><div className="range-inputs"><input type="number" min="0" inputMode="numeric" placeholder="최소 (원)" aria-label="최소 총예산" value={draft.budgetMin} onChange={e => setDraft(p => ({ ...p, budgetMin: e.target.value }))} /><span className="range-sep">~</span><input type="number" min="0" inputMode="numeric" placeholder="최대 (원)" aria-label="최대 총예산" value={draft.budgetMax} onChange={e => setDraft(p => ({ ...p, budgetMax: e.target.value }))} /></div></div>
      <Select id="campaign-format" label="콘텐츠 형식" value={draft.format} onChange={format => setDraft(p => ({ ...p, format }))} options={CONTENT_FORMATS.map(option => ({ value: option.value, label: option.label, hint: option.hint }))} placeholder="형식 선택" />
      <Select id="campaign-revisions" label="검수·수정 횟수" value={String(draft.revisions)} onChange={value => setDraft(p => ({ ...p, revisions: Number(value) }))} options={REVISIONS.map(count => ({ value: String(count), label: count === 3 ? "3회" : `${count}회` }))} />
    </div><p className="small-muted">포투런 이용료는 무료입니다. 광고 보수·제품 제공·촬영 등 필요한 비용을 포함한 총예산을 입력해 주세요. 계약과 지급은 외부에서 진행합니다.</p></fieldset>
    <fieldset className="form-section" hidden={step !== 3} disabled={step !== 3}><legend>산출물·권리</legend><div className="form-grid">
      <label className="full-width">산출물·필수 메시지<textarea required maxLength={5000} value={draft.deliverables} onChange={e => setDraft(p => ({ ...p, deliverables: e.target.value }))} placeholder="영상 수, 노출 분량, 필수 메시지와 금지 표현 등" /></label>
      <Select id="campaign-rights-use" label="2차 활용" value={draft.rightsUse} onChange={use => setDraft(p => ({ ...p, rightsUse: use }))} options={SECONDARY_USE.map(value => ({ value, label: value }))} />
      <Select id="campaign-rights-competitor" label="경쟁사 제한" value={draft.rightsCompetitor} onChange={competitor => setDraft(p => ({ ...p, rightsCompetitor: competitor }))} options={COMPETITOR_LIMIT.map(value => ({ value, label: value }))} />
    </div></fieldset>
    <div className="form-actions">{step > 0 ? <button className="button quiet" type="button" onClick={() => { setError(""); setStep(step - 1); }}>이전</button> : null}<button className="button quiet" type="submit" name="action" value="draft" formNoValidate disabled={busy}>초안 저장</button>{step < 3 ? <button className="button primary" type="button" onClick={advanceStep}>다음</button> : <button className="button primary" type="submit" name="action" value="submit" disabled={busy || !business?.verified}>매칭 요청 접수</button>}<button className="button quiet" type="button" onClick={() => { if (composeReturn === "creators") setTab("creators"); setComposing(false); setEditing(undefined); setDraft(emptyDraft); setComposeReturn(null); }}>목록으로</button></div>
    {!business?.verified ? <p className="action-consent">기업 인증을 완료하면 매칭 요청을 접수할 수 있습니다.</p> : null}
  </form>;

  if (!session) return <><PostHogSync analyticsId={null} surface="advertiser" role={null} /><SessionLoading error={loading ? undefined : error} label="로그인 상태를 확인하고 있습니다…" homeUrl={mainSiteUrl} /></>;
  return <AppShell homeUrl={mainSiteUrl} wide={!!session.user && tab === "workspace" && !composing} alert={error} status={success} chrome={session.user ? {
    role: "business", userName: session.user.name, identityName: business?.name || undefined, notifications, unread: notifications.filter(item => !item.read_at).length, busy, bellOpen,
    onBellOpenChange: setBellOpen,
    onReadNotification: async id => { await act(`notifications/${id}/read/`, {}, ""); },
    onOpenNotification: item => openNotification(item.target),
    onLogout: () => { void logout(); },
    navigation: { value: tab, onChange: key => { setTab(key); setError(""); setSuccess(""); setComposing(false); } },
  } : undefined}>
    <PostHogSync analyticsId={session.analytics_id ?? null} surface="advertiser" role={session.user ? "business" : null} />
    {!session.user ? <RoleEntry csrf={session.csrf_token} configured={session.oauth_configured} business /> : loading ? <LoadingBlock tall label="대시보드를 불러오고 있습니다…" /> : <>
      {verificationToken ? <section className="setup-notice"><p>요청한 회사 이메일의 인증 링크를 확인합니다.</p><button className="button primary" disabled={busy} onClick={async () => { const ok = await act("verification/email/confirm/", { token: verificationToken }, "회사 이메일 확인이 완료되었습니다."); if (ok) { setVerificationToken(""); sessionStorage.removeItem("porturun_company_proof"); window.history.replaceState(null, "", "/"); openCompose(); } }}>회사 이메일 인증 완료하기</button></section> : null}
      {tab === "overview" ? <BusinessOverview campaigns={campaigns} offers={offers} unread={notifications.filter(item => !item.read_at).length} verified={!!business?.verified} onWorkspace={() => setTab("workspace")} onOpenThread={openThread} onCompose={() => openCompose()} onDiscover={() => setTab("creators")} onCompany={() => setTab("company")} onOpenAlerts={() => setBellOpen(true)} /> : null}
      {tab === "workspace" ? composing ? (onboarding && !editing ? onboardingPanel : <section className="matching-section"><h2>{editing ? "의뢰 수정" : "새 의뢰"}</h2><p className="section-description">목표와 조건을 단계별로 알려주세요. {editingMode === "DIRECT" ? "접수하면 크리에이터에게 바로 공개됩니다." : "접수 후 포투런 상담방이 열립니다."}</p>{campaignForm}</section>) : (!workspaceReady && !campaigns.length && !offers.length ? <LoadingBlock tall label="채팅 목록을 불러오고 있습니다…" /> : <CollaborationWorkspace side="business" campaigns={campaigns} offers={offers} csrf={session.csrf_token} onChanged={reload} onNew={() => openCompose()} onEdit={openCompose} onClose={setClosing} onPublish={(campaign, publish) => void act(`campaigns/${campaign.id}/publish/`, { publish }, publish ? "캠페인을 공개했습니다." : "캠페인을 비공개로 전환했습니다.")} onProfile={() => setTab("company")} onDiscover={() => setTab("creators")} />) : null}
      {tab === "creators" ? <CreatorDiscovery campaigns={campaigns} csrf={session.csrf_token} onChanged={reload} onOpenThread={openThread} onNew={() => openCompose(undefined, "creators")} highlightCampaignId={lastCampaignId} /> : null}
      {tab === "company" && business ? <div className="settings-groups">
        <div className="page-header"><div><h2>기업</h2><p>기업 정보가 변경되면 인증을 다시 진행합니다.</p></div><div className="page-header-actions"><Badge tone={business.verified ? "success" : "warn"}>{business.status_label}</Badge></div></div>
        <section className="report-section settings">
          <p className="section-description">인증은 거래 이행이나 지급 능력을 보증하지 않습니다.</p>
          {business.review_note ? <p className="small-muted">{business.review_note}</p> : null}
          {infoForm("기업 저장")}
          {needsVerification ? verification(business) : <LegalNotice />}
        </section>
      </div> : null}
      {tab === "settings" ? <SettingsGroups side="business" csrf={session.csrf_token} contact={session.contact} userName={session.user.name} busy={busy} onToggleEmail={enabled => void toggleEmail(enabled)} onLogout={() => { void logout(); }} /> : null}
      <ConfirmDialog open={!!closing} danger busy={busy} title="이 요청을 종료할까요?" description="진행 중인 섭외 제안도 함께 종료됩니다. 종료 후에는 다시 열 수 없습니다." confirmLabel="요청 종료" onCancel={() => setClosing(undefined)} onConfirm={() => { const target = closing; setClosing(undefined); if (target) void act(`campaigns/${target.id}/close/`, {}, "요청을 종료했습니다."); }} />
    </>}
  </AppShell>;
}
