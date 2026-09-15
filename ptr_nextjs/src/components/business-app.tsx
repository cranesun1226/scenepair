"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { message, number, timestamp } from "@/lib/creator-api";
import { matchingApi, type BusinessSession, type Campaign, type MatchingNotification, type Offer } from "@/lib/matching-api";
import { NotificationList, OfferList } from "./matching-shared";

type CampaignDraft = Omit<Campaign, "id" | "status" | "status_label" | "public_note" | "next_update_at" | "created_at">;
const emptyDraft: CampaignDraft = { title: "", brand: "", product_url: "", category: "", objective: "", audience: "", budget_min: 0, budget_max: 0, format: "YouTube 롱폼 PPL", schedule: "", deliverables: "", rights: "해당 YouTube 영상 게시만 허용. 2차 활용·광고 집행은 별도 협의", revisions: 1 };

export function BusinessApp({ notice }: { notice?: string }) {
  const [session, setSession] = useState<BusinessSession>();
  const [tab, setTab] = useState("profile");
  const [campaigns, setCampaigns] = useState<Campaign[]>([]);
  const [offers, setOffers] = useState<Offer[]>([]);
  const [notifications, setNotifications] = useState<MatchingNotification[]>([]);
  const [error, setError] = useState(notice ? message(notice) : "");
  const [success, setSuccess] = useState("");
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [name, setName] = useState("");
  const [website, setWebsite] = useState("");
  const [representative, setRepresentative] = useState("");
  const [email, setEmail] = useState("");
  const [emailEnabled, setEmailEnabled] = useState(false);
  const [verificationToken, setVerificationToken] = useState("");
  const [draft, setDraft] = useState<CampaignDraft>(emptyDraft);
  const [editing, setEditing] = useState<string>();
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
    const token = new URLSearchParams(window.location.search).has("verify_email") ? window.location.hash.slice(1) : "";
    if (token) { setVerificationToken(token); window.history.replaceState(null, "", "/?verify_email=1"); }
    void reload(controller.signal).catch(e => { if (!controller.signal.aborted) setError(e.message); }).finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, []);

  useEffect(() => {
    if (!session?.business) return;
    setName(session.business.name); setWebsite(session.business.website); setRepresentative(session.business.representative);
    setEmail(session.business.corporate_email || session.business.login_email); setEmailEnabled(session.email_enabled);
  }, [session]);

  async function act(path: string, data: unknown, result: string) {
    if (!session) return;
    setBusy(true); setError(""); setSuccess("");
    try { await matchingApi(`business/${path}`, session.csrf_token, data); await reload(); setSuccess(result); }
    catch (e) { setError((e as Error).message); }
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
      await reload(); setDraft(emptyDraft); setEditing(undefined); setTab("requests"); setSuccess(submit ? "매칭 요청을 접수했습니다. 포투런이 조건을 검토한 뒤 안내드립니다." : "요청 초안을 저장했습니다.");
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

  const business = session?.business;
  return <main id="main" className="business-page">
    {error ? <div role="alert" className="notice">{error}</div> : null}{success ? <div role="status" className="success-notice">{success}</div> : null}
    {loading ? <p role="status" className="loading">기업 서비스를 준비하고 있습니다…</p> : !session?.user ? <section className="creator-welcome business-welcome"><div><p className="eyebrow">기업을 위한 포투런</p><h1>우리 브랜드에 맞는<br />유튜버와 연결하세요</h1><p>캠페인 조건을 알려주세요.<br />포투런이 참여 의향과 조건을 확인해 제안드립니다.</p><ol className="welcome-steps"><li>기업 정보와 인증 등록</li><li>예산·일정에 맞춰 비공개 섭외</li><li>후보 비교부터 최종 조건 조율까지</li></ol><p className="small-muted">초기 파일럿은 포투런 이용료가 무료입니다. 유튜버 광고 보수는 별도이며, 매칭 성사를 보장하지 않습니다.</p></div><div className="connect-panel"><h2>기업 담당자로 시작하기</h2><p>Google 계정으로 로그인한 뒤 기업을 등록합니다. YouTube 채널·분석 권한은 요청하지 않습니다.</p>{!session?.oauth_configured ? <p className="setup-notice">Google 로그인 설정을 준비하고 있습니다.</p> : null}<form className="oauth-form" method="post" action="/api/business/auth/google/start/"><input type="hidden" name="csrfmiddlewaretoken" value={session?.csrf_token || ""} /><label className="consent"><input type="checkbox" name="consent" value="yes" required disabled={!session?.oauth_configured} /><span><a href="/terms" target="_blank" rel="noreferrer">이용 안내</a>와 <a href="/privacy" target="_blank" rel="noreferrer">개인정보 처리 안내</a>를 확인하고 기업 서비스 이용에 동의합니다.</span></label><button className="button primary" disabled={!session?.oauth_configured || !session.csrf_token}>Google로 기업 로그인</button></form></div></section> : <>
      <div className="dashboard-heading"><div><h1>기업 매칭</h1><p>{business?.name || session.user.name} · 포투런이 섭외와 협의를 함께합니다.</p></div><button className="button quiet" disabled={busy} onClick={async () => { await act("auth/logout/", {}, ""); window.location.assign("/"); }}>로그아웃</button></div>
      <nav className="tabs business-tabs" aria-label="기업 메뉴">{[["new", "매칭 요청"], ["requests", "요청 현황"], ["offers", "받은 제안"], ["profile", "기업 정보"], ["notifications", "알림"]].map(([key, label]) => <button key={key} aria-current={tab === key ? "page" : undefined} onClick={() => { setTab(key); setError(""); setSuccess(""); }}>{label}{key === "notifications" && notifications.some(n => !n.read_at) ? <span className="unread-dot" aria-label="읽지 않은 알림" /> : null}</button>)}</nav>
      {verificationToken ? <section className="setup-notice"><p>요청한 회사 이메일의 인증 링크를 확인합니다.</p><button className="button primary" disabled={busy} onClick={async () => { await act("verification/email/confirm/", { token: verificationToken }, "회사 이메일 확인이 완료되었습니다."); setVerificationToken(""); window.history.replaceState(null, "", "/"); }}>회사 이메일 인증 완료하기</button></section> : null}
      {tab === "profile" && business ? <section className="matching-section"><div className="card-heading"><h2>기업 정보와 인증</h2><span className="status-badge">{business.status_label}</span></div><p className="section-description">회사 도메인 이메일을 확인하거나, 회사 이메일이 없다면 증빙자료를 제출해 주세요. 인증은 거래 이행이나 지급 능력을 보증하지 않습니다.</p>
        <form className="matching-form profile-form" onSubmit={e => { e.preventDefault(); void act("profile/", { name, website, representative, email_enabled: emailEnabled }, "기업 정보를 저장했습니다. 정보가 변경되면 다시 인증해 주세요."); }}><div className="form-grid"><label>기업명<input required maxLength={120} value={name} onChange={e => setName(e.target.value)} /></label><label>담당자 이름<input required maxLength={80} value={representative} onChange={e => setRepresentative(e.target.value)} /></label><label className="full-width">기업 사이트 URL<input type="url" required value={website} onChange={e => setWebsite(e.target.value)} placeholder="https://company.co.kr" /></label></div><label className="consent"><input type="checkbox" checked={emailEnabled} onChange={e => setEmailEnabled(e.target.checked)} /><span>인증 결과·매칭 진행 안내를 이메일({business.login_email})로도 받겠습니다.</span></label>{!session.email_available ? <p className="small-muted">이메일 알림 발송을 준비 중입니다. 현재 안내는 서비스 내 알림에서 확인할 수 있습니다.</p> : null}<button className="button primary" disabled={busy} type="submit">기업 정보 저장</button></form>
        <div className="verification-grid"><section className="matching-card"><h3>회사 이메일로 인증</h3><p>기업 사이트와 같은 도메인의 이메일을 사용해 주세요. Google 로그인 이메일과 같으면 별도 인증 메일 없이 확인할 수 있습니다.</p><form className="matching-form" onSubmit={e => { e.preventDefault(); void act("verification/email/", { email }, email.toLowerCase() === business.login_email.toLowerCase() ? "회사 이메일 확인이 완료되었습니다." : "인증 메일을 보냈습니다. 요청한 브라우저에서 링크를 열어주세요."); }}><label>회사 이메일<input type="email" required maxLength={254} value={email} onChange={e => setEmail(e.target.value)} /></label><button className="button quiet" disabled={busy || !business.name} type="submit">회사 이메일 확인</button></form></section><section className="matching-card"><h3>회사 이메일이 없나요?</h3><p>재직증명서, 사업자등록증 또는 기업과 담당자의 관계를 확인할 수 있는 자료를 제출해 주세요. 검수 후 연락드리겠습니다.</p><p className="small-muted">주민등록번호·개인 주소 등 불필요한 개인정보는 가려주세요. PDF·PNG·JPG, 파일당 5MB 이하, 최대 3개. 자료는 운영자만 열람하며 검수 처리 후 30일이 지나면 삭제합니다.</p><form ref={uploadRef} className="matching-form" onSubmit={upload}><label>인증자료 첨부<input type="file" name="document" accept=".pdf,.png,.jpg,.jpeg" required /></label><label className="consent"><input type="checkbox" name="consent" value="yes" required /><span>기업 인증 검수를 위한 자료 처리에 동의합니다.</span></label><button className="button quiet" disabled={busy || !business.name} type="submit">자료 제출·검수 요청</button></form>{business.documents.map(document => <div className="document-row" key={document.id}><span>{document.filename} · {timestamp(document.uploaded_at)}</span><button className="button quiet" disabled={busy} onClick={() => void act(`verification/documents/${document.id}/delete/`, {}, "자료를 삭제했습니다.")}>삭제</button></div>)}</section></div>{business.review_note ? <p className="setup-notice preserve-text">{business.review_note}</p> : null}
      </section> : null}
      {tab === "new" ? <section className="matching-section"><h2>{editing ? "매칭 요청 수정" : "새 매칭 요청"}</h2><p className="section-description">실제 집행할 예산과 일정을 알려주세요. 포투런이 조건을 확인한 뒤 유튜버를 섭외합니다.</p>{!business?.verified ? <p className="setup-notice">기업 인증 완료 후 접수할 수 있습니다. 먼저 초안을 저장하거나 기업 정보에서 인증해 주세요.</p> : null}<form className="matching-form campaign-form" onSubmit={saveRequest}><div className="form-grid">{[["title", "요청 제목"], ["brand", "브랜드·제품"], ["category", "업종"], ["objective", "캠페인 목표"], ["audience", "목표 시청자"], ["schedule", "희망 일정"]].map(([key, label]) => <label key={key}>{label}<input required maxLength={key === "category" ? 80 : ["title", "brand"].includes(key) ? 120 : 300} value={String(draft[key as keyof CampaignDraft])} onChange={e => setDraft(previous => ({ ...previous, [key]: e.target.value }))} /></label>)}<label className="full-width">제품 URL (선택)<input type="url" value={draft.product_url} onChange={e => setDraft(p => ({ ...p, product_url: e.target.value }))} /></label><label>최소 총예산(원)<input type="number" min="1" required value={draft.budget_min || ""} onChange={e => setDraft(p => ({ ...p, budget_min: Number(e.target.value) }))} /></label><label>최대 총예산(원)<input type="number" min={draft.budget_min || 1} required value={draft.budget_max || ""} onChange={e => setDraft(p => ({ ...p, budget_max: Number(e.target.value) }))} /></label><label>콘텐츠 형식<select value={draft.format} onChange={e => setDraft(p => ({ ...p, format: e.target.value }))}><option>YouTube 롱폼 PPL</option><option>YouTube Shorts</option><option>별도 협의</option></select></label><label>검수·수정 횟수<input type="number" min="0" max="20" required value={draft.revisions} onChange={e => setDraft(p => ({ ...p, revisions: Number(e.target.value) }))} /></label><label className="full-width">산출물·필수 메시지<textarea required maxLength={5000} value={draft.deliverables} onChange={e => setDraft(p => ({ ...p, deliverables: e.target.value }))} placeholder="영상 수, PPL 분량, 필수 메시지와 금지 표현 등" /></label><label className="full-width">콘텐츠 활용 권리·경쟁사 제한<textarea required maxLength={5000} value={draft.rights} onChange={e => setDraft(p => ({ ...p, rights: e.target.value }))} /></label></div><p className="small-muted">포투런 이용료는 무료입니다. 광고 보수·제품 제공·촬영 등 필요한 비용을 포함한 총예산을 입력해 주세요. 계약과 지급은 외부에서 진행합니다.</p><div className="form-actions"><button className="button quiet" type="submit" name="action" value="draft" disabled={busy}>초안 저장</button><button className="button primary" type="submit" name="action" value="submit" disabled={busy || !business?.verified}>매칭 요청 접수</button>{editing ? <button className="button quiet" type="button" onClick={() => { setEditing(undefined); setDraft(emptyDraft); }}>새 요청 작성</button> : null}</div></form></section> : null}
      {tab === "requests" ? <section className="matching-section"><h2>요청 현황</h2>{campaigns.length ? <div className="card-list">{campaigns.map(campaign => <article className="matching-card" key={campaign.id}><div className="card-heading"><h3>{campaign.title}</h3><span className="status-badge">{campaign.status_label}</span></div><p>{campaign.brand} · {number(campaign.budget_min)}~{number(campaign.budget_max)}원 · {campaign.schedule}</p><p className="preserve-text">{campaign.public_note || "초안을 저장했습니다. 기업 인증 후 접수해 주세요."}</p>{campaign.next_update_at ? <p className="small-muted">다음 안내: {timestamp(campaign.next_update_at)}</p> : <p className="small-muted">{["DRAFT", "CLOSED", "COMPLETED"].includes(campaign.status) ? "" : "운영팀이 검토 후 다음 안내 시점을 알려드립니다."}</p>}<div className="form-actions">{["DRAFT", "NEEDS_INFO"].includes(campaign.status) ? <button className="button quiet" onClick={() => { setDraft(campaign); setEditing(campaign.id); setTab("new"); }}>수정·접수하기</button> : null}{!["CLOSED", "COMPLETED", "AGREED"].includes(campaign.status) ? <button className="button quiet" disabled={busy} onClick={() => { if (window.confirm("이 요청을 종료할까요? 진행 중인 섭외 제안도 종료됩니다.")) void act(`campaigns/${campaign.id}/close/`, {}, "요청을 종료했습니다."); }}>요청 종료</button> : null}</div></article>)}</div> : <div className="empty-report"><p>등록한 매칭 요청이 없습니다. 예산과 일정을 입력해 첫 요청을 시작해 주세요.</p><button className="button primary" onClick={() => setTab("new")}>매칭 요청 작성</button></div>}</section> : null}
      {tab === "offers" ? <OfferList offers={offers} side="business" csrf={session.csrf_token} reload={reload} setError={setError} /> : null}
      {tab === "notifications" ? <NotificationList items={notifications} busy={busy} onRead={id => act(`notifications/${id}/read/`, {}, "")} /> : null}
    </>}
  </main>;
}
