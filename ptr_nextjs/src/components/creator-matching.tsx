"use client";

import { useEffect, useState } from "react";
import { matchingApi, type Collaboration, type MatchingNotification, type Offer } from "@/lib/matching-api";
import { NotificationList, OfferList } from "./matching-shared";
import { groupCreatorOffers } from "@/lib/workspace-home";

const emptyProfile: Collaboration = { available: false, categories: "", excluded_categories: "", minimum_fee: 0, formats: "YouTube 롱폼 PPL", availability: "", notes: "" };

export function CreatorMatching({ channelId, csrf, channelStatus }: { channelId?: string; csrf: string; channelStatus?: string }) {
  const [tab, setTab] = useState("offers");
  const [now, setNow] = useState(Date.now);
  const [profile, setProfile] = useState(emptyProfile);
  const [offers, setOffers] = useState<Offer[]>([]);
  const [notifications, setNotifications] = useState<MatchingNotification[]>([]);
  const [email, setEmail] = useState("");
  const [emailEnabled, setEmailEnabled] = useState(false);
  const [emailAvailable, setEmailAvailable] = useState(false);
  const [consent, setConsent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const groups = groupCreatorOffers(offers, now);

  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 60_000);
    return () => clearInterval(timer);
  }, []);

  async function reload(signal?: AbortSignal) {
    const [proposals, alerts, conditions] = await Promise.all([
      matchingApi<{ offers: Offer[] }>("matching/offers/", undefined, undefined, signal),
      matchingApi<{ notifications: MatchingNotification[] }>("matching/notifications/", undefined, undefined, signal),
      channelId ? matchingApi<{ profile: Collaboration; email: string; email_enabled: boolean; email_available: boolean }>(`matching/channels/${channelId}/profile/`, undefined, undefined, signal) : Promise.resolve(null),
    ]);
    if (signal?.aborted) return;
    setOffers(proposals.offers); setNotifications(alerts.notifications);
    if (conditions) { setProfile(conditions.profile); setEmail(conditions.email); setEmailEnabled(conditions.email_enabled); setEmailAvailable(conditions.email_available); setConsent(conditions.profile.available); }
  }
  useEffect(() => {
    const controller = new AbortController(); setLoading(true); setProfile(emptyProfile); setError(""); setSuccess("");
    void reload(controller.signal).catch(e => { if (!controller.signal.aborted) setError(e.message); }).finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [channelId]);

  return <section className="creator-matching"><div className="card-heading"><h2>광고 제안과 협업</h2></div><nav className="tabs" role="tablist" aria-label="협업 메뉴">{[["offers", "광고 제안"], ["ongoing", "진행 중 협업"], ["profile", "협업 조건"], ["notifications", "알림"]].map(([key, label]) => <button key={key} role="tab" aria-selected={tab === key} aria-current={tab === key ? "page" : undefined} onClick={() => { setTab(key); setError(""); setSuccess(""); }}>{label}{key === "offers" && groups.proposals.length ? ` ${groups.proposals.length}` : key === "ongoing" && groups.ongoing.length ? ` ${groups.ongoing.length}` : null}</button>)}</nav>{error ? <div role="alert" className="notice">{error}</div> : null}{success ? <div role="status" className="success-notice">{success}</div> : null}{loading ? <p role="status">협업 정보를 확인하고 있습니다…</p> : <>
    {tab === "offers" && channelId && !profile.available ? <div className="workspace-start"><h3>어떤 광고 제안을 받고 싶으세요?</h3><p>가능한 업종과 보수, 일정을 등록해 주세요.</p><button className="button primary" onClick={() => setTab("profile")}>협업 조건 등록</button></div> : null}
    {tab === "profile" ? channelId ? <section className="matching-section"><p className="section-description">채널 분석과 별도로 협업 조건을 등록해 주세요. 포투런 운영팀이 조건을 검토하고 캠페인을 제안합니다. 기업에는 개별 제안에서 공유를 승인한 정보만 전달됩니다.</p><form className="matching-form" onSubmit={async e => { e.preventDefault(); setBusy(true); setError(""); setSuccess(""); try { await matchingApi(`matching/channels/${channelId}/profile/save/`, csrf, { ...profile, consent, email_enabled: emailEnabled }); await reload(); setSuccess("협업 조건을 저장했습니다."); } catch (e) { setError((e as Error).message); } finally { setBusy(false); } }}><label className="consent"><input type="checkbox" className="check" checked={profile.available} disabled={channelStatus !== "CONNECTED"} onChange={e => setProfile(p => ({ ...p, available: e.target.checked }))} /><span>이 채널로 브랜드 매칭에 참여합니다.</span></label><div className="form-grid">{[["categories", "협업 가능 업종"], ["excluded_categories", "제외 업종 (선택)"], ["formats", "가능한 콘텐츠 형식"], ["availability", "가능 일정"]].map(([key, label]) => <label key={key}>{label}<input required={profile.available && key !== "excluded_categories"} maxLength={key === "formats" ? 120 : 300} value={String(profile[key as keyof Collaboration])} onChange={e => setProfile(p => ({ ...p, [key]: e.target.value }))} /></label>)}<label>최소 희망 보수(원)<input type="number" min="0" value={profile.minimum_fee || ""} onChange={e => setProfile(p => ({ ...p, minimum_fee: Number(e.target.value) }))} /></label><label className="full-width">추가 협업 조건<textarea maxLength={5000} value={profile.notes} onChange={e => setProfile(p => ({ ...p, notes: e.target.value }))} /></label></div>{profile.available ? <label className="consent"><input type="checkbox" className="check" required checked={consent} onChange={e => setConsent(e.target.checked)} /><span>포투런 운영팀이 협업 조건과 채널 분석 정보를 검토해 캠페인을 제안하는 데 동의합니다. 기업 공유는 제안별로 승인합니다.</span></label> : null}<label className="consent"><input type="checkbox" className="check" checked={emailEnabled} disabled={!email} onChange={e => setEmailEnabled(e.target.checked)} /><span>매칭 제안과 진행 안내를 이메일{email ? `(${email})` : ""}로도 받겠습니다.</span></label>{!email ? <p className="small-muted">계정 연락처에서 이메일을 등록하고 수신 확인을 완료해 주세요.</p> : null}{!emailAvailable ? <p className="small-muted">이메일 발송을 준비 중입니다. 현재 제안은 받은 제안과 서비스 내 알림에서 확인해 주세요.</p> : null}<button className="button primary" disabled={busy}>협업 조건 저장</button></form></section> : <p className="empty-report">협업 조건을 등록하려면 먼저 채널을 연결해 주세요.</p> : null}
    {tab === "offers" ? <><OfferList offers={groups.proposals} side="creator" csrf={csrf} reload={reload} setError={setError} />{profile.available && !groups.proposals.length ? <button className="button quiet" onClick={() => setTab("profile")}>협업 조건 수정</button> : null}</> : null}
    {tab === "ongoing" ? <><OfferList offers={groups.ongoing} side="creator" csrf={csrf} reload={reload} setError={setError} ongoing />{groups.history.length ? <details className="workspace-history"><summary>지난 제안·협업</summary><OfferList offers={groups.history} side="creator" csrf={csrf} reload={reload} setError={setError} ongoing /></details> : null}</> : null}
    {tab === "notifications" ? <NotificationList items={notifications} busy={busy} onRead={async id => { setBusy(true); try { await matchingApi(`matching/notifications/${id}/read/`, csrf, {}); await reload(); } catch (e) { setError((e as Error).message); } finally { setBusy(false); } }} onOpen={item => { setError(""); setSuccess(""); setTab(["offers", "ongoing", "profile"].includes(item.target) ? item.target : "offers"); }} /> : null}
  </>}</section>;
}
