"use client";

import type { ReactNode } from "react";
import type { MatchingNotification } from "@/lib/matching-api";
import { NotificationBell } from "./matching-shared";
import { BlockList } from "./safety-report";
import { SurfaceBrand } from "./surface-brand";
import { LegalNotice, Tabs } from "./ui";

/** 양 탭 공통 페이지 뼈대: 상단 헤더·1차 탭·본문 패널·전역 알림 영역을 고정한다. */
export function AppShell({ entry = false, workspace = false, alert, status, children }: {
  entry?: boolean;
  workspace?: boolean;
  alert?: string;
  status?: string;
  children: ReactNode;
}) {
  return <main id="main" className={entry ? "app-page app-page--entry" : `app-page${workspace ? " workspace-page" : ""}`}>
    {alert ? <div role="alert" className="notice">{alert}</div> : null}
    {status ? <div role="status" className="success-notice">{status}</div> : null}
    {children}
  </main>;
}

export function AppHeader({ title, homeUrl, notifications, busy, bellOpen, onBellOpenChange, onReadNotification, onOpenNotification, onLogout }: {
  title: string;
  homeUrl: string;
  notifications: MatchingNotification[];
  busy: boolean;
  bellOpen: boolean;
  onBellOpenChange: (open: boolean) => void;
  onReadNotification: (id: number) => Promise<void>;
  onOpenNotification: (item: MatchingNotification) => void;
  onLogout: () => void;
}) {
  return <>
    <h1 className="visually-hidden">{title}</h1>
    <div className="dashboard-heading"><SurfaceBrand href={homeUrl} />
      <div className="heading-actions">
        <NotificationBell items={notifications} busy={busy} open={bellOpen} onOpenChange={onBellOpenChange} onRead={onReadNotification} onOpen={onOpenNotification} />
        <button className="button quiet" disabled={busy} onClick={onLogout}>로그아웃</button>
      </div>
    </div>
  </>;
}

export function AppTabs({ label, tabs, value, onChange }: {
  label: string;
  tabs: { key: string; label: string }[];
  value: string;
  onChange: (key: string) => void;
}) {
  return <Tabs className="app-tabs" label={label} value={value} onChange={onChange} items={tabs} />;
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
