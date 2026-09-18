"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";
import Image from "next/image";
import logo from "../../public/brand/logo-color.webp";
import symbol from "../../public/brand/symbol-color.png";
import type { MatchingNotification } from "@/lib/matching-api";
import { CONSOLE_DEFAULT_TAB, CONSOLE_NAV, consoleTabKeys, consoleTabMeta, type ConsoleRole } from "@/lib/console-nav";
import { NotificationBell } from "./matching-shared";
import { BlockList } from "./safety-report";
import { LegalNotice } from "./ui";

export const APP_TAB_KEYS: Record<ConsoleRole, string[]> = {
  creator: consoleTabKeys("creator"),
  business: consoleTabKeys("business"),
};

const ROLE_LABEL: Record<ConsoleRole, string> = { creator: "인플루언서", business: "광고주" };

function initials(name: string) {
  const clean = name.trim();
  if (!clean) return "?";
  return clean.split(/\s+/)[0].slice(0, 2).toUpperCase();
}

function NavIcon({ tabKey }: { tabKey: string }) {
  const common = { width: 19, height: 19, viewBox: "0 0 20 20", fill: "none", stroke: "currentColor", strokeWidth: 1.7, strokeLinecap: "round", strokeLinejoin: "round", "aria-hidden": true } as const;
  switch (tabKey) {
    case "overview":
      return <svg {...common}><rect x="2.5" y="2.5" width="6.2" height="6.2" rx="1.6" /><rect x="11.3" y="2.5" width="6.2" height="6.2" rx="1.6" /><rect x="2.5" y="11.3" width="6.2" height="6.2" rx="1.6" /><rect x="11.3" y="11.3" width="6.2" height="6.2" rx="1.6" /></svg>;
    case "workspace":
      return <svg {...common}><path d="M3 5.5A2.5 2.5 0 0 1 5.5 3h9A2.5 2.5 0 0 1 17 5.5v5a2.5 2.5 0 0 1-2.5 2.5H8l-3.4 2.8a.6.6 0 0 1-1-1L4.6 13H3.6A2.6 2.6 0 0 1 3 10.5Z" /></svg>;
    case "market":
    case "creators":
      return <svg {...common}><circle cx="10" cy="10" r="7.2" /><path d="m13.6 6.4-2.3 4.9-4.9 2.3 2.3-4.9Z" /></svg>;
    case "channel":
      return <svg {...common}><path d="M3 17h14" /><path d="M6.2 17v-3.4M10 17v-6M13.8 17V8.6" /></svg>;
    case "company":
      return <svg {...common}><rect x="4" y="3.5" width="12" height="13" rx="1.6" /><path d="M7.6 7h1.2M11.2 7h1.2M7.6 9.8h1.2M11.2 9.8h1.2" /><path d="M8.6 16.5v-3h2.8v3" /></svg>;
    case "settings":
      return <svg {...common}><circle cx="10" cy="10" r="5" /><g fill="currentColor" stroke="none"><rect x="9.1" y="2.5" width="1.8" height="2.6" rx="0.6" /><rect x="9.1" y="2.5" width="1.8" height="2.6" rx="0.6" transform="rotate(45 10 10)" /><rect x="9.1" y="2.5" width="1.8" height="2.6" rx="0.6" transform="rotate(90 10 10)" /><rect x="9.1" y="2.5" width="1.8" height="2.6" rx="0.6" transform="rotate(135 10 10)" /><rect x="9.1" y="2.5" width="1.8" height="2.6" rx="0.6" transform="rotate(180 10 10)" /><rect x="9.1" y="2.5" width="1.8" height="2.6" rx="0.6" transform="rotate(225 10 10)" /><rect x="9.1" y="2.5" width="1.8" height="2.6" rx="0.6" transform="rotate(270 10 10)" /><rect x="9.1" y="2.5" width="1.8" height="2.6" rx="0.6" transform="rotate(315 10 10)" /></g><circle cx="10" cy="10" r="1.7" /></svg>;
    default:
      return <svg {...common}><circle cx="10" cy="10" r="2.6" /><path d="M10 2.8v2M10 15.2v2M2.8 10h2M15.2 10h2M4.9 4.9l1.4 1.4M13.7 13.7l1.4 1.4M15.1 4.9l-1.4 1.4M6.3 13.7l-1.4 1.4" /></svg>;
  }
}

type AppChrome = {
  role: ConsoleRole;
  userName: string;
  notifications: MatchingNotification[];
  /** 읽지 않은 알림 수. 채팅 메뉴 배지로도 쓴다. */
  unread: number;
  busy: boolean;
  bellOpen: boolean;
  onBellOpenChange: (open: boolean) => void;
  onReadNotification: (id: number) => Promise<void>;
  onOpenNotification: (item: MatchingNotification) => void;
  onLogout: () => void;
  navigation?: { value: string; onChange: (key: string) => void };
};

/** 세션 조회가 실패해도 로그인 화면을 먼저 그리지 않는다. */
export function SessionLoading({ error, label, homeUrl }: { error?: string; label: string; homeUrl: string }) {
  return <main id="main" className="session-loading">
    {error ? <div role="alert"><p>{error}</p><div className="session-loading-actions"><button type="button" className="button quiet" onClick={() => window.location.reload()}>다시 시도</button><a className="button quiet" href={homeUrl}>홈으로</a></div></div>
      : <p role="status">{label}</p>}
  </main>;
}

/** 사이드바 우선 콘솔 셸: 고정 사이드바 + 스크롤 메인 컬럼. */
export function AppShell({ homeUrl, wide = false, alert, status, chrome, children }: {
  homeUrl: string;
  wide?: boolean;
  alert?: string;
  status?: string;
  chrome?: AppChrome;
  children: ReactNode;
}) {
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const menuButtonRef = useRef<HTMLButtonElement>(null);
  const wasOpen = useRef(false);
  const navigation = chrome?.navigation;
  const role = chrome?.role;
  const sections = role ? CONSOLE_NAV[role] : [];
  const meta = role && navigation ? consoleTabMeta(role, navigation.value) : undefined;

  useEffect(() => {
    if (!sidebarOpen) return;
    function onKeyDown(event: KeyboardEvent) { if (event.key === "Escape") setSidebarOpen(false); }
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [sidebarOpen]);

  useEffect(() => {
    if (wasOpen.current && !sidebarOpen) menuButtonRef.current?.focus();
    wasOpen.current = sidebarOpen;
  }, [sidebarOpen]);

  if (!chrome) {
    return <main id="main" className="console-entry">
      <div className="console-entry-brand">
        <a className="console-entry-home" href={homeUrl} aria-label="포투런 홈으로 이동">
          <Image src={logo} alt="" className="console-entry-logo" priority sizes="132px" />
        </a>
      </div>
      <div className="console-entry-body">
        {alert ? <div role="alert" className="notice">{alert}</div> : null}
        {status ? <div role="status" className="success-notice">{status}</div> : null}
        {children}
      </div>
    </main>;
  }

  function select(key: string) {
    setSidebarOpen(false);
    navigation?.onChange(key);
  }

  return <div className="console">
    <aside className={`console-sidebar${sidebarOpen ? " open" : ""}`} aria-label="콘솔 메뉴">
      <a className="console-brand" href={homeUrl} aria-label="포투런 홈으로 이동">
        <Image src={symbol} alt="" className="console-brand-symbol" priority sizes="30px" />
        <span className="console-brand-text">Porturun<span className="console-role-chip" data-role={chrome.role}>{ROLE_LABEL[chrome.role]}</span></span>
      </a>
      {navigation ? <nav className="console-nav" aria-label={`${ROLE_LABEL[chrome.role]} 메뉴`}>
        {sections.map((section, index) => <div className="console-nav-section" key={section.id}>
          <h2 className={index === 0 ? "visually-hidden" : "console-nav-heading"}>{section.label}</h2>
          {section.items.map(item => {
            const active = navigation.value === item.key;
            const badge = item.key === "workspace" && chrome.unread > 0 ? chrome.unread : 0;
            return <button key={item.key} type="button" className="console-nav-item" aria-current={active ? "page" : undefined} onClick={() => select(item.key)}>
              <NavIcon tabKey={item.key} />
              <span>{item.label}</span>
              {badge > 0 ? <span className="console-nav-badge" aria-hidden="true">{badge > 9 ? "9+" : badge}</span> : null}
              {badge > 0 ? <span className="visually-hidden">, 읽지 않은 알림 {badge}개</span> : null}
            </button>;
          })}
        </div>)}
      </nav> : null}
      {navigation ? <div className="console-help">
        <p>도움이 필요하신가요?<small>시작 가이드에서 다음 단계를 확인하세요.</small></p>
        <button type="button" className="console-help-action" onClick={() => select(CONSOLE_DEFAULT_TAB)}>시작 가이드 보기</button>
      </div> : null}
      <div className="console-sidebar-footer">
        <div className="console-user">
          <span className="console-avatar" aria-hidden="true">{initials(chrome.userName)}</span>
          <span className="console-user-name">{chrome.userName}<small>{ROLE_LABEL[chrome.role]}</small></span>
        </div>
        <button type="button" className="console-logout" title="로그아웃" aria-label="로그아웃" disabled={chrome.busy} onClick={chrome.onLogout}>
          <svg width="18" height="18" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth={1.7} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M8 3.5H5.8A2.3 2.3 0 0 0 3.5 5.8v8.4a2.3 2.3 0 0 0 2.3 2.3H8" /><path d="M13 6.5 16.5 10 13 13.5M16.3 10H7.5" /></svg>
        </button>
      </div>
    </aside>
    {sidebarOpen ? <button type="button" className="console-scrim" aria-label="메뉴 닫기" onClick={() => setSidebarOpen(false)} /> : null}
    <main id="main" className="console-main">
      <h1 className="visually-hidden">Porturun {ROLE_LABEL[chrome.role]} 콘솔</h1>
      <div className="console-topbar">
        <button type="button" ref={menuButtonRef} className="console-menu-button" aria-label="메뉴 열기" aria-expanded={sidebarOpen} onClick={() => setSidebarOpen(true)}>
          <svg width="20" height="20" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round" aria-hidden="true"><path d="M3.5 5.5h13M3.5 10h13M3.5 14.5h13" /></svg>
        </button>
        {meta ? <span className="console-topbar-title">{meta.label}<small>{meta.caption}</small></span> : null}
        <div className="console-topbar-actions">
          <NotificationBell items={chrome.notifications} busy={chrome.busy} open={chrome.bellOpen} onOpenChange={chrome.onBellOpenChange} onRead={chrome.onReadNotification} onOpen={chrome.onOpenNotification} />
        </div>
      </div>
      <div className={`console-content${wide ? " console-content--wide" : ""}`}>
        {alert ? <div role="alert" className="notice">{alert}</div> : null}
        {status ? <div role="status" className="success-notice">{status}</div> : null}
        {children}
      </div>
    </main>
  </div>;
}

/** 양 탭 공통 설정 묶음: 차단·알림·계정 순서를 고정한다. */
export function SettingsGroups({ side, csrf, contact, userName, busy, onToggleEmail, onLogout }: {
  side: "business" | "creator";
  csrf: string;
  contact: { email: string; email_verified: boolean; email_enabled: boolean };
  userName: string;
  busy: boolean;
  onToggleEmail: (enabled: boolean) => void;
  onLogout: () => void;
}) {
  return <div className="settings-groups">
    <div className="page-header"><div><h2>설정</h2><p>차단·알림·계정을 관리합니다.</p></div></div>
    <BlockList side={side} csrf={csrf} />
    <section className="report-section settings"><h2>알림</h2>
      {contact.email_verified && contact.email ? <div className="switch-field">
        <button type="button" role="switch" aria-checked={contact.email_enabled} aria-label="이메일 알림" className={contact.email_enabled ? "switch active" : "switch"} onClick={() => onToggleEmail(!contact.email_enabled)}><span className="switch-knob" aria-hidden="true" /></button>
        <span className="switch-text">진행 안내를 카카오 계정 이메일로도 받기<small>{contact.email}</small></span>
      </div> : <p className="small-muted">카카오 계정에 확인된 이메일이 없어 이메일 알림을 사용할 수 없습니다. 진행 안내는 화면의 알림으로 확인할 수 있습니다.</p>}
    </section>
    <section className="report-section settings"><h2>계정</h2>
      <p>{userName}님 · 카카오 계정으로 로그인 중입니다.</p>
      <button className="button quiet" disabled={busy} onClick={onLogout}>로그아웃</button>
      <p className="small-muted">계정 연동 해제와 탈퇴는 카카오 계정의 연결된 서비스 관리에서 진행할 수 있습니다.</p><LegalNotice />
    </section>
  </div>;
}
