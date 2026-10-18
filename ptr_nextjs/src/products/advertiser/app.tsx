"use client";

import { VideoReviewWorkspace } from "@/components/video-review";

import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { ApiError, isLoginRequired, message } from "@/lib/creator-api";
import { clearApiReads } from "@/lib/api-read";
import { matchingApi, type BusinessSession } from "@/lib/matching-api";
import { needsBusinessVerification } from "@/lib/session-transfer";
import { CONSOLE_DEFAULT_TAB } from "@/lib/console-nav";
import { safeExternalUrl } from "@/lib/external-links";
import {
  AdvertiserWaitlistGate,
  AdvertiserWelcome,
  type WaitlistProfile,
} from "@/components/advertiser-gate";
import { guardNavigation, useUnsavedChanges } from "@/components/use-unsaved-changes";
import { usePanelPerformance } from "@/components/use-panel-performance";
import { BusinessEntry } from "@/components/business-entry";
import { IdentityAvatar } from "@/components/identity-avatar";
import { BusinessFields } from "@/components/business-fields";
import { applicationErrors } from "@/lib/safety";
import { BusinessLogoEditor } from "@/components/business-logo-editor";
import {
  APP_TAB_KEYS,
  AppShell,
  SessionLoading,
  useBfcacheReload,
  useConsumeNotice,
} from "@/components/app-shell";
import dynamic from "next/dynamic";
import { useChatWorkspace } from "@/components/use-chat-workspace";
const ChatMain = dynamic(
  () => import("@/components/collaboration-workspace").then((m) => m.ChatMain),
  {
    loading: ChatMainLoading,
  },
);
const ChatPanelList = dynamic(
  () => import("@/components/collaboration-workspace").then((m) => m.ChatPanelList),
  { loading: ChatSidebarLoading },
);
// 기본 탭이 아닌 무거운 패널·모달은 별도 청크로 나눠 초기 JS를 줄인다.
const CreatorChannelList = dynamic(
  () => import("@/components/creator-channel-list").then((module) => module.CreatorChannelList),
  { loading: CreatorDiscoveryLoading },
);
const CreditWalletPanel = dynamic(
  () => import("@/components/credit-wallet").then((module) => module.CreditWalletPanel),
  { loading: CreditWalletLoading },
);
import {
  ChatMainLoading,
  ChatSidebarLoading,
  CreditWalletLoading,
  SettingsLoading,
  ConsolePanelLoading,
  CreatorDiscoveryLoading,
} from "@/components/console-loading";
import { Badge, LoadingBlock, LegalNotice, SectionHeader } from "@/components/ui";

import { writeProductTab } from "@/lib/product-routing";
import { notifyThreadChange, pushUrlOnce, useUrlTab, useThreadId } from "@/components/use-url-tab";
import { PostHogSync } from "@/components/posthog-sync";
import { needsSignupCompletion } from "@/lib/signup-routing";
import { SignupCompletion } from "@/components/signup-completion";
import { pruneSelectionsForTab } from "@/lib/console-nav";

const AdvertiserSettings = dynamic(() => import("./settings").then((m) => m.AdvertiserSettings), {
  loading: SettingsLoading,
});

type BusinessAppProps = {
  notice?: string;
  initialSession?: BusinessSession;
  initialTab?: string;
  mainHomeUrl: string;
};

/** Account changes unmount every draft, dialog and pending account-local state. */
export function BusinessApp(props: BusinessAppProps) {
  const [activeSession, setActiveSession] = useState(props.initialSession);
  const [rechecking, setRechecking] = useState(false);
  const [sessionError, setSessionError] = useState("");
  useEffect(() => {
    let controller: AbortController | undefined;
    const verify = (event: Event) => {
      const reason = (event as CustomEvent).detail;
      if (
        !["LOGIN_REQUIRED", "VERIFICATION_REQUIRED", "SIGNUP_REQUIRED", "SESSION_CHANGED"].includes(
          reason,
        )
      )
        return;
      clearApiReads();
      controller?.abort();
      setActiveSession(undefined);
      setSessionError("");
      if (reason === "LOGIN_REQUIRED") {
        setRechecking(false);
        setSessionError(message(reason));
        return;
      }
      controller = new AbortController();
      const request = controller;
      setRechecking(true);
      void matchingApi<BusinessSession>("business/auth/me/", undefined, undefined, request.signal)
        .then((me) => {
          if (!request.signal.aborted) setActiveSession(me);
        })
        .catch((e) => {
          if (!request.signal.aborted) setSessionError(e.message);
        })
        .finally(() => {
          if (!request.signal.aborted) setRechecking(false);
        });
    };
    window.addEventListener("porturun:access-reset", verify);
    return () => {
      controller?.abort();
      window.removeEventListener("porturun:access-reset", verify);
    };
  }, []);
  const onSessionScope = useCallback((next: BusinessSession) => {
    setActiveSession((previous) => (previous?.csrf_token === next.csrf_token ? previous : next));
  }, []);
  if (rechecking || sessionError)
    return (
      <>
        <PostHogSync analyticsId={null} surface="advertiser" role={null} />
        <SessionLoading
          error={sessionError || undefined}
          label="로그인 상태를 확인하고 있습니다…"
        />
      </>
    );
  return (
    <BusinessAccount
      key={activeSession?.csrf_token || "session-pending"}
      {...props}
      initialSession={activeSession}
      onSessionScope={onSessionScope}
    />
  );
}

function BusinessAccount({
  notice,
  initialSession,
  initialTab,
  mainHomeUrl,
  onSessionScope,
}: BusinessAppProps & { onSessionScope: (session: BusinessSession) => void }) {
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  const [session, setSession] = useState<BusinessSession | undefined>(initialSession);
  const [tab, setTab] = useUrlTab("tab", APP_TAB_KEYS.business, CONSOLE_DEFAULT_TAB.business, {
    pruneSelections: "business",
    product: "advertiser",
    initial: initialTab,
  });
  /** 이전 의뢰 링크는 채팅 목록으로 연결한다. */
  const displayTab = tab === "requests" ? "workspace" : tab;
  const [error, setError] = useState(notice && notice !== "EMAIL_VERIFIED" ? message(notice) : "");
  const [success, setSuccess] = useState(
    notice === "EMAIL_VERIFIED"
      ? "이메일 확인을 완료했습니다. 로그인하면 신청한 단계로 이어집니다."
      : "",
  );
  const [busy, setBusy] = useState(false);
  const [emailBusy, setEmailBusy] = useState(false);
  const [loading, setLoading] = useState(!initialSession);
  const [profileErrors, setProfileErrors] = useState<Record<string, string>>({});
  const [editingInfo, setEditingInfo] = useState(false);
  const [name, setName] = useState("");
  const [website, setWebsite] = useState("");
  const [representative, setRepresentative] = useState("");
  const [registrationNumber, setRegistrationNumber] = useState("");
  const [registeredRepresentative, setRegisteredRepresentative] = useState("");
  const [contactPhone, setContactPhone] = useState("");
  const [contactEmail, setContactEmail] = useState("");
  const [description, setDescription] = useState("");
  const [products, setProducts] = useState("");
  useBfcacheReload();
  useConsumeNotice(notice);

  async function reload(signal?: AbortSignal, knownSession?: BusinessSession) {
    const me =
      knownSession ||
      (await matchingApi<BusinessSession>("business/auth/me/", undefined, undefined, signal));
    if (signal?.aborted || !mounted.current) return;
    if (me.business?.status !== session?.business?.status) {
      setError("");
      setSuccess("");
    }
    if (!knownSession) {
      setSession(me);
      onSessionScope(me);
    }
  }

  useEffect(() => {
    if (initialSession) return;
    const controller = new AbortController();
    void matchingApi<BusinessSession>("business/auth/me/", undefined, undefined, controller.signal)
      .then((me) => {
        if (!controller.signal.aborted) {
          setSession(me);
          onSessionScope(me);
        }
      })
      .catch((error) => {
        if (!controller.signal.aborted) setError(error.message);
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [initialSession, onSessionScope]);

  useEffect(() => {
    if (!session?.business || editingInfo) return;
    // eslint-disable-next-line react-hooks/set-state-in-effect -- 편집 중인 입력은 보존하고 서버의 최신 회사 정보를 입력 초깃값으로 반영한다.
    setName(session.business.name);
    setWebsite(session.business.pending_website || session.business.website);
    setRepresentative(session.business.representative);
    setDescription(session.business.description || "");
    setProducts(session.business.products || "");
    setRegistrationNumber(session.business.legal_verification?.registration_number || "");
    setRegisteredRepresentative(
      session.business.legal_verification?.registered_representative || "",
    );
    setContactPhone(session.business.contact_phone);
    setContactEmail(session.business.contact_email);
  }, [session, editingInfo]);

  const profileDirty =
    editingInfo &&
    JSON.stringify([
      name,
      website,
      representative,
      contactPhone,
      contactEmail,
      description,
      products,
      registrationNumber,
      registeredRepresentative,
    ]) !==
      JSON.stringify([
        session?.business?.name,
        session?.business?.pending_website || session?.business?.website,
        session?.business?.representative,
        session?.business?.contact_phone,
        session?.business?.contact_email,
        session?.business?.description || "",
        session?.business?.products || "",
        session?.business?.legal_verification?.registration_number || "",
        session?.business?.legal_verification?.registered_representative || "",
      ]);
  const infoProtection = useUnsavedChanges(profileDirty, editingInfo && busy, undefined, () =>
    setEditingInfo(false),
  );

  async function act(path: string, data: unknown, result: string) {
    if (!session || busy) return false;
    setBusy(true);
    setError("");
    setSuccess("");
    try {
      const saved = await matchingApi<{ business?: BusinessSession["business"] }>(
        `business/${path}`,
        session.csrf_token,
        data,
      );
      if (saved.business)
        setSession((current) => (current ? { ...current, business: saved.business! } : current));
      setSuccess(result);
      await reload().catch(() =>
        setError("변경사항은 저장했습니다. 최신 목록을 보려면 새로고침해 주세요."),
      );
      return true;
    } catch (e) {
      // 세션이 이미 끝난 상태의 로그아웃은 성공으로 보고 홈으로 이동한다.
      if (isLoginRequired(e)) {
        window.location.assign("/");
        return false;
      }
      if (e instanceof ApiError)
        setProfileErrors(
          Object.fromEntries(
            Object.entries(e.fieldErrors).map(([key, values]) => [key, values.join(" ")]),
          ),
        );
      setError((e as Error).message);
      return false;
    } finally {
      setBusy(false);
    }
  }

  async function logout() {
    if (!session) return;
    setBusy(true);
    setError("");
    setSuccess("");
    try {
      const result = await matchingApi<{ unstamp_url: string }>(
        "business/auth/logout/",
        session.csrf_token,
        {},
      );
      window.location.assign(result.unstamp_url);
    } catch (e) {
      // 세션이 이미 끝난 상태의 로그아웃은 성공으로 보고 홈으로 이동한다.
      if (isLoginRequired(e)) {
        window.location.assign("/");
        return;
      }
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function saveBusiness(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const invalid = applicationErrors({
      name,
      website,
      representative,
      contact_phone: contactPhone,
      registration_number: registrationNumber,
      registered_representative: registeredRepresentative,
    });
    setProfileErrors(invalid);
    if (Object.keys(invalid).length) {
      const form = event.currentTarget;
      requestAnimationFrame(() =>
        form.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus(),
      );
      return;
    }
    const websiteChanged =
      !!session?.business?.verified && website.trim() !== session.business.website;
    const saved = await act(
      "profile/",
      {
        name,
        website,
        representative,
        registration_number: registrationNumber,
        registered_representative: registeredRepresentative,
        contact_phone: contactPhone,
        contact_email: contactEmail,
        description,
        products,
      },
      websiteChanged
        ? "광고주 정보를 저장했습니다. 새 사이트 주소는 운영진 확인 후 탐색 목록에 반영됩니다."
        : "광고주 정보를 저장했습니다.",
    );
    if (saved) setEditingInfo(false);
  }

  async function submitWaitlist(profile: WaitlistProfile) {
    return await act(
      "waitlist/",
      profile,
      "신청 정보를 저장했습니다. 등록한 담당자 번호로 운영진이 연락드립니다.",
    );
  }

  async function toggleEmail(enabled: boolean) {
    if (!session || emailBusy) return;
    setEmailBusy(true);
    setError("");
    try {
      const result = await matchingApi<{ email_enabled: boolean }>(
        "account/email-notifications/",
        session.csrf_token,
        { enabled },
      );
      setSession(
        (previous) =>
          previous && {
            ...previous,
            contact: { ...previous.contact, email_enabled: result.email_enabled },
          },
      );
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setEmailBusy(false);
    }
  }

  async function withdraw() {
    if (!session) return;
    setBusy(true);
    setError("");
    setSuccess("");
    try {
      const result = await matchingApi<{ unstamp_url: string }>(
        "account/withdraw/",
        session.csrf_token,
        { confirm: true },
      );
      window.location.assign(result.unstamp_url);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const threadId = useThreadId();
  const chatWorkspace = useChatWorkspace(
    "business",
    session?.user && !needsSignupCompletion(session) && session.business?.verified
      ? session.csrf_token
      : "",
    displayTab === "workspace",
  );
  const loadWorkspace = chatWorkspace.refresh;
  usePanelPerformance("advertiser", displayTab, !loading, "painted");

  function selectNavigation(key: string) {
    guardNavigation(() => selectNavigationUnchecked(key), {
      preserveChatDrafts: key === "workspace",
    });
  }
  function selectNavigationUnchecked(key: string) {
    if (key === "workspace" && displayTab === "workspace") {
      const url = new URL(window.location.href);
      url.searchParams.delete("thread");
      url.searchParams.delete("chatView");
      window.history.replaceState(null, "", url);
      notifyThreadChange();
    }
    setTab(key);
    setError("");
    setSuccess("");
  }

  function openThread(id: string) {
    guardNavigation(() => openThreadUnchecked(id), { preserveChatDrafts: true });
  }
  function openThreadUnchecked(id: string) {
    setError("");
    setSuccess("");
    const url = new URL(window.location.href);
    // 채팅 탭 안의 방 갈아타기는 히스토리를 늘리지 않는다. 첫 진입만 push한다.
    const roomSwitch = tab === "workspace" && url.searchParams.has("thread");
    url.searchParams.set("thread", id);
    writeProductTab(url, "advertiser", "workspace");
    pruneSelectionsForTab(url, "business", "workspace");
    if (roomSwitch) window.history.replaceState(window.history.state, "", url);
    else pushUrlOnce(url);
    notifyThreadChange();
    setTab("workspace");
  }

  const business = session?.business;
  const businessWebsite = safeExternalUrl(business?.website);
  const gated = session ? needsBusinessVerification(session) : false;
  const welcoming = Boolean(session?.user && business?.verified && business.needs_onboarding);

  async function start(compose: boolean) {
    if (!session || busy) return;
    const ok = await act("onboarding/complete/", {}, "");
    if (!ok) return;
    setTab(compose ? "company" : "creators");
  }

  const infoForm = (after: string) => (
    <form className="matching-form profile-form" onSubmit={saveBusiness}>
      <BusinessFields
        value={{
          name,
          website,
          representative,
          contact_phone: contactPhone,
          registration_number: registrationNumber,
          registered_representative: registeredRepresentative,
        }}
        busy={busy}
        errors={profileErrors}
        onChange={(value) => {
          setName(value.name);
          setWebsite(value.website);
          setRepresentative(value.representative);
          setContactPhone(value.contact_phone);
          setRegistrationNumber(value.registration_number || "");
          setRegisteredRepresentative(value.registered_representative || "");
          setProfileErrors({});
        }}
      />
      {business?.pending_website ? (
        <p className="small-muted">
          현재 공개 주소: {business.website}
          <br />
          변경 검토 중: {business.pending_website}
        </p>
      ) : (
        <p className="small-muted">사이트 주소를 변경하면 운영진 확인 후 탐색 목록에 반영됩니다.</p>
      )}
      <label>
        담당자 이메일
        <input
          name="contact_email"
          type="email"
          autoComplete="email"
          required
          maxLength={254}
          value={contactEmail}
          disabled={busy}
          aria-invalid={!!profileErrors.contact_email}
          onChange={(e) => setContactEmail(e.target.value)}
        />
        {profileErrors.contact_email ? (
          <span className="field-error">{profileErrors.contact_email}</span>
        ) : null}
      </label>
      <label>
        기업 소개
        <textarea
          maxLength={300}
          value={description}
          onChange={(e) => setDescription(e.target.value)}
          disabled={busy}
        />
      </label>
      <label>
        주요 사업·제품
        <textarea
          maxLength={5000}
          value={products}
          onChange={(e) => setProducts(e.target.value)}
          disabled={busy}
        />
      </label>
      <div className="form-actions sticky-form-actions">
        <button className="button primary" disabled={busy} type="submit">
          {busy ? "저장 중…" : after}
        </button>
      </div>
    </form>
  );

  const completeSignup = useCallback(async () => {
    const me = await matchingApi<BusinessSession>("business/auth/me/");
    if (!me.user || needsSignupCompletion(me)) throw new Error("가입 상태를 다시 확인해 주세요.");
    onSessionScope(me);
    setSession(me);
  }, [onSessionScope]);

  if (needsSignupCompletion(session))
    return (
      <SignupCompletion
        role="business"
        onCompleted={completeSignup}
        initialSession={session}
        next={
          typeof window === "undefined" ? "/" : window.location.pathname + window.location.search
        }
      />
    );
  if (!session)
    return (
      <>
        <PostHogSync analyticsId={null} surface="advertiser" role={null} />
        <SessionLoading
          error={loading ? undefined : error}
          label="로그인 상태를 확인하고 있습니다…"
        />
      </>
    );
  const gatedContent =
    business &&
    (displayTab === "credits" && business.has_credit_history ? (
      <>
        <CreditWalletPanel key={session.csrf_token} csrf={session.csrf_token} />
        <button className="button quiet" onClick={() => selectNavigation("company")}>
          광고주 확인으로 돌아가기
        </button>
      </>
    ) : (
      <>
        <AdvertiserWaitlistGate
          key={business.status}
          business={business}
          csrf={session.csrf_token}
          busy={busy}
          onSubmit={submitWaitlist}
          onRefresh={reload}
          onLogout={() => {
            void logout();
          }}
        />
        {business.has_credit_history ? (
          <button className="button quiet" onClick={() => selectNavigation("credits")}>
            기존 크레딧 내역·환불
          </button>
        ) : null}
      </>
    ));
  return (
    <AppShell
      mobileHeader={displayTab === "workspace" && threadId ? false : undefined}
      mainHomeUrl={mainHomeUrl}
      alert={error}
      status={success}
      chrome={
        session.user && !gated && !welcoming
          ? {
              role: "business",
              ready: !loading,
              userName: session.user.name,
              identityName: business?.name || undefined,
              avatarUrl: business?.logo_url || undefined,
              busy,
              onLogout: () => {
                void logout();
              },
              navigation: { value: displayTab, onChange: selectNavigation },
            }
          : undefined
      }
      panel={
        session.user && !gated && !welcoming ? (
          <ChatPanelList workspace={chatWorkspace} currentId={threadId} onOpenThread={openThread} />
        ) : undefined
      }
    >
      <PostHogSync
        analyticsId={session.analytics_id ?? null}
        surface="advertiser"
        role={session.user ? "business" : null}
        analyticsAllowed={session.legal_state?.analytics_allowed}
      />
      {!session.user ? (
        <BusinessEntry
          unified={session.unified_auth}
          mainHomeUrl={mainHomeUrl}
          csrf={session.csrf_token}
          enrollment={session.pending_enrollment}
          notice={notice}
        />
      ) : loading ? (
        business?.verified ? (
          <ConsolePanelLoading side="business" tab={displayTab} />
        ) : (
          <LoadingBlock tall label="콘솔을 불러오고 있습니다…" />
        )
      ) : gated && business ? (
        gatedContent
      ) : welcoming && business ? (
        <AdvertiserWelcome
          business={business}
          busy={busy}
          onStart={(compose) => void start(compose)}
          onLogout={() => void logout()}
        />
      ) : (
        <>
          {displayTab === "workspace" ? (
            <ChatMain
              side="business"
              workspace={chatWorkspace}
              csrf={session.csrf_token}
              onChanged={loadWorkspace}
              onOpenThread={openThread}
              onProfile={() => setTab("company")}
              onDiscover={() => setTab("creators")}
            />
          ) : null}
          {displayTab === "creators" ? (
            <CreatorChannelList
              key={session.csrf_token}
              csrf={session.csrf_token}
              onChanged={loadWorkspace}
              onOpenThread={openThread}
            />
          ) : null}
          {displayTab === "review" ? (
            <VideoReviewWorkspace
              key={session.csrf_token}
              side="business"
              csrf={session.csrf_token}
            />
          ) : null}
          {displayTab === "credits" ? (
            <CreditWalletPanel key={session.csrf_token} csrf={session.csrf_token} />
          ) : null}
          {displayTab === "company" && business ? (
            <div className="business-channel-view">
              <section className="channel-summary business-summary">
                <div className="identity-summary">
                  <IdentityAvatar src={business.logo_url} name={business.name} company />
                  <div>
                    <h2>{business.name}</h2>
                    <p className="channel-meta">
                      <Badge tone="success">{business.status_label}</Badge>
                    </p>
                  </div>
                </div>
                {businessWebsite ? (
                  <a
                    className="button quiet"
                    aria-label="광고주 사이트 열기 (새 창)"
                    href={businessWebsite}
                    target="_blank"
                    rel="noopener noreferrer"
                  >
                    광고주 사이트<span className="business-site-open-label"> 열기</span> ↗
                  </a>
                ) : null}
              </section>
              <div className="settings-groups">
                <section className="report-section settings">
                  <SectionHeader
                    title="기본 정보"
                    actions={
                      !editingInfo ? (
                        <button className="button quiet" onClick={() => setEditingInfo(true)}>
                          정보 수정
                        </button>
                      ) : undefined
                    }
                  />
                  {!business.legal_verification?.verified ? (
                    <p className="notice">
                      신규 구매·협업 확정을 위해 사업자등록번호와 등록상 대표자 확인이 필요합니다.
                      광고주 정보를 보완하면 고객지원에서 검토합니다.
                    </p>
                  ) : null}
                  {editingInfo ? (
                    <BusinessLogoEditor
                      business={business}
                      csrf={session.csrf_token}
                      onChanged={reload}
                    />
                  ) : null}
                  <p className="small-muted business-verification-note">
                    승인은 거래 이행이나 지급 능력을 보증하지 않습니다.
                  </p>
                  {!business.legal_verification?.verified ? (
                    <p className="notice">
                      신규 구매·협업 확정을 위해 사업자등록번호와 등록상 대표자 확인이 필요합니다.
                      광고주 정보를 보완하면 고객지원에서 검토합니다.
                    </p>
                  ) : null}
                  {editingInfo ? (
                    <>
                      {infoForm("변경 저장")}
                      <button
                        className="button quiet"
                        disabled={busy}
                        onClick={() => infoProtection.request(() => setEditingInfo(false))}
                      >
                        편집 취소
                      </button>
                    </>
                  ) : (
                    <dl className="detail-list company-info-summary">
                      {[
                        ["기업 소개", business.description || ""],
                        ["주요 사업·제품", business.products || ""],
                        ["광고주명", business.name],
                        ["공개 사이트", business.website],
                        ["검토 중인 사이트", business.pending_website],
                        ["담당자", business.representative],
                        ["전화번호", business.contact_phone],
                        ["이메일", business.contact_email],
                      ]
                        .filter(([, value]) => value)
                        .map(([label, value]) => (
                          <div key={label}>
                            <dt>{label}</dt>
                            <dd>{value}</dd>
                          </div>
                        ))}
                    </dl>
                  )}
                  <LegalNotice />
                </section>
              </div>
            </div>
          ) : null}
          {displayTab === "settings" ? (
            <AdvertiserSettings
              key={session.csrf_token}
              csrf={session.csrf_token}
              legalState={session.legal_state}
              onLegalChanged={() => {
                clearApiReads();
                void matchingApi<BusinessSession>("business/auth/me/")
                  .then((me) => {
                    setSession(me);
                    onSessionScope(me);
                  })
                  .catch((error) => setError(message(error.message)));
              }}
              contact={session.contact}
              userName={session.user.name}
              busy={busy || emailBusy}
              onToggleEmail={(enabled) => void toggleEmail(enabled)}
              onLogout={() => {
                void logout();
              }}
              onWithdraw={() => void withdraw()}
            />
          ) : null}
          {infoProtection.dialog}
        </>
      )}
    </AppShell>
  );
}
