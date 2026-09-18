"use client";

import type { ReactNode } from "react";
import type { MatchingNotification } from "@/lib/matching-api";
import { NotificationBell } from "./matching-shared";
import { BlockList } from "./safety-report";
import { SurfaceBrand } from "./surface-brand";
import { LegalNotice, TabPanel, Tabs } from "./ui";

type AppRole = "creator" | "business";

const APP_NAVIGATION = {
  creator: {
    title: "인플루언서 작업 공간",
    label: "인플루언서 메뉴",
    tabs: [{ key: "workspace", label: "채팅" }, { key: "market", label: "탐색" }, { key: "channel", label: "채널" }, { key: "settings", label: "설정" }],
  },
  business: {
    title: "기업 작업 공간",
    label: "기업 메뉴",
    tabs: [{ key: "workspace", label: "채팅" }, { key: "creators", label: "탐색" }, { key: "company", label: "기업" }, { key: "settings", label: "설정" }],
  },
} satisfies Record<AppRole, { title: string; label: string; tabs: { key: string; label: string }[] }>;

export const APP_TAB_KEYS = {
  creator: APP_NAVIGATION.creator.tabs.map(tab => tab.key),
  business: APP_NAVIGATION.business.tabs.map(tab => tab.key),
};

type AppChrome = {
  role: AppRole;
  homeUrl: string;
  notifications: MatchingNotification[];
  busy: boolean;
  bellOpen: boolean;
  onBellOpenChange: (open: boolean) => void;
  onReadNotification: (id: number) => Promise<void>;
  onOpenNotification: (item: MatchingNotification) => void;
  onLogout: () => void;
  navigation?: { value: string; onChange: (key: string) => void };
};

/** 두 앱의 헤더·1차 탐색·본문 경계를 한 곳에서 구성한다. */
export function AppShell({ entry = false, workspace = false, alert, status, chrome, children }: {
  entry?: boolean;
  workspace?: boolean;
  alert?: string;
  status?: string;
  chrome?: AppChrome;
  children: ReactNode;
}) {
  const navigation = chrome?.navigation;
  const config = chrome ? APP_NAVIGATION[chrome.role] : null;
  return <main id="main" className={entry ? "app-page app-page--entry" : `app-page${workspace ? " app-page--workspace" : ""}`}>
    {chrome && config ? <header className="app-header">
      <h1 className="visually-hidden">{config.title}</h1>
      <SurfaceBrand href={chrome.homeUrl} />
      <div className="heading-actions">
        <NotificationBell items={chrome.notifications} busy={chrome.busy} open={chrome.bellOpen} onOpenChange={chrome.onBellOpenChange} onRead={chrome.onReadNotification} onOpen={chrome.onOpenNotification} />
        <button className="button quiet" disabled={chrome.busy} onClick={chrome.onLogout}>로그아웃</button>
      </div>
    </header> : null}
    {navigation && config ? <Tabs className="app-tabs" label={config.label} value={navigation.value} onChange={navigation.onChange} items={config.tabs} /> : null}
    {alert ? <div role="alert" className="notice">{alert}</div> : null}
    {status ? <div role="status" className="success-notice">{status}</div> : null}
    {navigation && config ? <TabPanel className="app-content" label={config.label} value={navigation.value}>{children}</TabPanel> : <div className="app-content">{children}</div>}
  </main>;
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
