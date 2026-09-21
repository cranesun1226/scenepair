"use client";

import { useEffect, useRef, useState, type ReactNode, type RefObject } from "react";
import Image from "next/image";
import logo from "../../public/brand/logo-color.webp";
import type { MatchingNotification } from "@/lib/matching-api";
import { CONSOLE_NAV, consoleAllowedKeys, consoleTabMeta, type ConsoleRole } from "@/lib/console-nav";
import { isKeyboardActivation } from "@/lib/focus-origin";
import { consumeNoticeParam } from "@/lib/url-notice";
import { NotificationBell } from "./matching-shared";
import { MENU_OPEN_EVENT, THREAD_EVENT } from "./use-url-tab";
import { BlockList } from "./safety-report";
import { ConfirmDialog, LegalNotice } from "./ui";

export const APP_TAB_KEYS: Record<ConsoleRole, string[]> = {
  creator: consoleAllowedKeys("creator"),
  business: consoleAllowedKeys("business"),
};

const ROLE_LABEL: Record<ConsoleRole, string> = { creator: "인플루언서", business: "광고주" };

/** 데스크톱 패널 접힘 유지 키. 기기별 localStorage에만 둔다. */
const PANEL_COLLAPSED_KEY = "porturun:panel-collapsed";

function initials(name: string) {
  const clean = name.trim();
  if (!clean) return "?";
  return clean.split(/\s+/)[0].slice(0, 2).toUpperCase();
}

function NavIcon({ tabKey }: { tabKey: string }) {
  const common = { width: 19, height: 19, viewBox: "0 0 20 20", fill: "none", stroke: "currentColor", strokeWidth: 1.7, strokeLinecap: "round", strokeLinejoin: "round", "aria-hidden": true } as const;
  switch (tabKey) {
    case "workspace":
      return <svg {...common}><path d="M3 5.5A2.5 2.5 0 0 1 5.5 3h9A2.5 2.5 0 0 1 17 5.5v5a2.5 2.5 0 0 1-2.5 2.5H8l-3.4 2.8a.6.6 0 0 1-1-1L4.6 13H3.6A2.6 2.6 0 0 1 3 10.5Z" /></svg>;
    case "requests":
      return <svg {...common}><rect x="5" y="3" width="10" height="14" rx="1.6" /><path d="M8 7.5h4M8 10.2h4M8 12.8h2.6" /></svg>;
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
  /** 역할 정체성 이름(채널명·기업명). 없으면 userName으로 폴백한다. */
  identityName?: string;
  /** 정체성 아바타 사진 URL. 없으면 이니셜 폴백을 쓴다. */
  avatarUrl?: string;
  notifications: MatchingNotification[];
  /** 읽지 않은 알림 수. 서버 집계이며 채팅 메뉴 배지로도 쓴다. */
  unread: number;
  notificationsHasMore: boolean;
  notificationsLoadingMore: boolean;
  onLoadMoreNotifications: () => void;
  busy: boolean;
  bellOpen: boolean;
  onBellOpenChange: (open: boolean) => void;
  onReadNotification: (id: number) => Promise<void>;
  onOpenNotification: (item: MatchingNotification) => void;
  onLogout: () => void;
  navigation?: { value: string; onChange: (key: string) => void };
};

/** 사이드바 하단 정체성 행: 채널명·기업명을 앞에, 로그인 이름을 뒤에 둔다. */
function AccountMenu({ chrome, navigation, menuOpen, onMenuOpenChange, onMenuTriggerDetail, accountRef, accountButtonRef, firstMenuItemRef, onSelect }: {
  chrome: AppChrome;
  navigation: AppChrome["navigation"];
  menuOpen: boolean;
  onMenuOpenChange: (open: boolean) => void;
  onMenuTriggerDetail: (detail: number) => void;
  accountRef: RefObject<HTMLDivElement | null>;
  accountButtonRef: RefObject<HTMLButtonElement | null>;
  firstMenuItemRef: RefObject<HTMLButtonElement | null>;
  onSelect: (key: string, detail: number) => void;
}) {
  const identity = chrome.identityName?.trim() || chrome.userName;
  const detail = identity === chrome.userName ? ROLE_LABEL[chrome.role] : chrome.userName;
  return <div className="console-account" ref={accountRef}>
    {menuOpen ? <div className="console-menu" role="menu" aria-label="계정 메뉴" onKeyDown={event => {
      if (!["ArrowDown", "ArrowUp", "Home", "End"].includes(event.key)) return;
      event.preventDefault();
      const items = Array.from(event.currentTarget.querySelectorAll<HTMLButtonElement>('button:not(:disabled)'));
      const current = items.indexOf(document.activeElement as HTMLButtonElement);
      const next = event.key === "Home" ? 0 : event.key === "End" ? items.length - 1 : (current + (event.key === "ArrowDown" ? 1 : -1) + items.length) % items.length;
      items[next]?.focus();
    }}>
      {navigation ? <button ref={firstMenuItemRef} type="button" role="menuitem" className="console-menu-item" onClick={event => { onMenuOpenChange(false); if (isKeyboardActivation(event.detail)) accountButtonRef.current?.focus(); onSelect("settings", event.detail); }}>설정</button> : null}
      <button ref={navigation ? undefined : firstMenuItemRef} type="button" role="menuitem" className="console-menu-item" disabled={chrome.busy} onClick={chrome.onLogout}>로그아웃</button>
    </div> : null}
    <button ref={accountButtonRef} type="button" className="console-account-trigger" aria-haspopup="menu" aria-expanded={menuOpen} onClick={event => { onMenuTriggerDetail(event.detail); onMenuOpenChange(!menuOpen); }}>
      {chrome.avatarUrl ? <img className="console-avatar-photo" src={chrome.avatarUrl} alt="" width={34} height={34} /> : <span className="console-avatar" aria-hidden="true">{initials(identity)}</span>}
      <span className="console-user-name">{identity}<small>{detail}</small></span>
      <svg className="console-account-chevron" width="16" height="16" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="m5 12.5 5-5 5 5" /></svg>
    </button>
  </div>;
}

/** 뒤로가기로 복원된 콘솔(bfcache)은 서버 기준으로 다시 그린다. */
export function useBfcacheReload() {
  useEffect(() => {
    function onPageshow(event: PageTransitionEvent) {
      if (event.persisted) window.location.reload();
    }
    window.addEventListener("pageshow", onPageshow);
    return () => window.removeEventListener("pageshow", onPageshow);
  }, []);
}

/** 화면에 표시한 notice는 주소에서 지워 새로고침·공유에 남지 않게 한다. */
export function useConsumeNotice(notice?: string) {
  useEffect(() => {
    if (!notice) return;
    const url = new URL(window.location.href);
    if (consumeNoticeParam(url)) window.history.replaceState(null, "", url);
  }, [notice]);
}

/** 세션 조회가 실패해도 로그인 화면을 먼저 그리지 않는다. */
export function SessionLoading({ error, label }: { error?: string; label: string }) {
  return <main id="main" className="session-loading">
    {error ? <div role="alert"><p>{error}</p><div className="session-loading-actions"><button type="button" className="button quiet" onClick={() => window.location.reload()}>다시 시도</button><a className="button quiet" href="/">홈으로</a></div></div>
      : <p role="status">{label}</p>}
  </main>;
}

/** 좌측 패널 + 메인 2영역 셸. 상단바 없이 패널에 기능·채팅·계정을 둔다. */
export function AppShell({ wide = false, alert, status, chrome, panel, children }: {
  wide?: boolean;
  alert?: string;
  status?: string;
  chrome?: AppChrome;
  /** 좌측 패널의 채팅 목록 슬롯. 앱이 ChatPanelList를 내려준다. */
  panel?: ReactNode;
  children: ReactNode;
}) {
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [bellPlacement, setBellPlacement] = useState<"panel" | "rail" | "mobile">("panel");
  const menuButtonRef = useRef<HTMLButtonElement>(null);
  const sidebarRef = useRef<HTMLElement>(null);
  const scrimRef = useRef<HTMLButtonElement>(null);
  const firstNavButtonRef = useRef<HTMLButtonElement>(null);
  const wasOpen = useRef(false);
  const sidebarViaKeyboard = useRef(false);
  const [menuOpen, setMenuOpen] = useState(false);
  const menuViaKeyboard = useRef(false);
  const accountRef = useRef<HTMLDivElement>(null);
  const accountButtonRef = useRef<HTMLButtonElement>(null);
  const firstMenuItemRef = useRef<HTMLButtonElement>(null);
  const navigation = chrome?.navigation;
  const role = chrome?.role;
  /** 설정은 아바타 메뉴로만 진입한다. tab 키·URL은 그대로 둔다. */
  const sections = role ? CONSOLE_NAV[role].filter(section => section.id !== "settings") : [];
  const meta = role && navigation ? consoleTabMeta(role, navigation.value) : undefined;
  const [collapsed, setCollapsed] = useState(false);
  // 저장된 접힘은 마운트 후 반영한다. SSR과 첫 렌더를 펼침으로 일치시킨다.
  useEffect(() => {
    try {
      if (window.localStorage.getItem(PANEL_COLLAPSED_KEY) === "1") setCollapsed(true);
    } catch {
      // 저장 차단 환경은 펼침으로 둔다.
    }
  }, []);

  function toggleCollapsed() {
    const next = !collapsed;
    setCollapsed(next);
    try {
      if (next) window.localStorage.setItem(PANEL_COLLAPSED_KEY, "1");
      else window.localStorage.removeItem(PANEL_COLLAPSED_KEY);
    } catch {
      // 저장 차단 환경은 메모리 상태로만 유지한다.
    }
  }

  const searchFocusPending = useRef(false);

  function expandAndSearch() {
    searchFocusPending.current = true;
    if (window.matchMedia("(max-width: 920px)").matches) {
      sidebarViaKeyboard.current = false;
      setSidebarOpen(true);
    }
    if (collapsed) toggleCollapsed();
    if (!collapsed && (!window.matchMedia("(max-width: 920px)").matches || sidebarOpen)) {
      searchFocusPending.current = false;
      sidebarRef.current?.querySelector<HTMLInputElement>(".chat-search input")?.focus();
    }
  }

  useEffect(() => {
    if (!searchFocusPending.current || collapsed) return;
    if (window.matchMedia("(max-width: 920px)").matches && !sidebarOpen) return;
    searchFocusPending.current = false;
    sidebarRef.current?.querySelector<HTMLInputElement>(".chat-search input")?.focus();
  }, [collapsed, sidebarOpen]);

  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if (!panel || !(event.metaKey || event.ctrlKey) || event.shiftKey || event.altKey || event.key.toLowerCase() !== "k") return;
      const target = event.target as HTMLElement | null;
      if (target?.closest('input, textarea, [contenteditable="true"], dialog[open]')) return;
      event.preventDefault();
      expandAndSearch();
    }
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  });

  useEffect(() => {
    if (!sidebarOpen || window.matchMedia("(min-width: 921px)").matches) return;
    const previous = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => { document.body.style.overflow = previous; };
  }, [sidebarOpen]);

  useEffect(() => {
    if (!sidebarOpen) return;
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") { if (chrome?.bellOpen || menuOpen) return; sidebarViaKeyboard.current = true; setSidebarOpen(false); return; }
      if (event.key !== "Tab") return;
      const sidebarItems = Array.from(sidebarRef.current?.querySelectorAll<HTMLElement>('a[href], button:not([disabled]), input:not([disabled]), textarea:not([disabled]), select:not([disabled])') || []);
      const items = [...sidebarItems, ...(scrimRef.current ? [scrimRef.current] : [])]
        .filter(item => item.getClientRects().length > 0 && getComputedStyle(item).visibility !== "hidden");
      const first = items[0];
      const last = items.at(-1);
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last?.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first?.focus();
      }
    }
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [sidebarOpen, chrome?.bellOpen, menuOpen]);

  // 드로어·메뉴의 자동 포커스는 키보드 조작 때만 수행한다. 터치·마우스로 열 때
  // 프로그램 포커스를 옮기면 :focus-visible 링(검정 테두리)이 잔상으로 남는다.
  useEffect(() => {
    if (sidebarOpen && sidebarViaKeyboard.current) firstNavButtonRef.current?.focus();
  }, [sidebarOpen]);

  useEffect(() => {
    if (wasOpen.current && !sidebarOpen) {
      if (sidebarViaKeyboard.current) menuButtonRef.current?.focus();
      else if (sidebarRef.current?.contains(document.activeElement)) (document.activeElement as HTMLElement).blur();
      sidebarViaKeyboard.current = false;
    }
    wasOpen.current = sidebarOpen;
  }, [sidebarOpen]);

  useEffect(() => {
    if (menuOpen) {
      if (menuViaKeyboard.current) firstMenuItemRef.current?.focus();
    } else {
      menuViaKeyboard.current = false;
    }
  }, [menuOpen]);

  useEffect(() => {
    if (!menuOpen) return;
    function onPointerDown(event: PointerEvent) { if (accountRef.current && !accountRef.current.contains(event.target as Node)) setMenuOpen(false); }
    function onKeyDown(event: KeyboardEvent) { if (event.key === "Escape") { setMenuOpen(false); accountButtonRef.current?.focus(); } }
    document.addEventListener("pointerdown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => { document.removeEventListener("pointerdown", onPointerDown); document.removeEventListener("keydown", onKeyDown); };
  }, [menuOpen]);

  // 패널·알림에서 방을 고르면 모바일 드로어를 닫는다. 데스크톱 고정 패널에는 영향이 없다.
  // 채팅 메인의 목록 복귀는 반대로 드로어를 열어 방 목록을 보여준다.
  useEffect(() => {
    function close() { setSidebarOpen(false); }
    function open() { setSidebarOpen(true); }
    window.addEventListener(THREAD_EVENT, close);
    window.addEventListener(MENU_OPEN_EVENT, open);
    return () => { window.removeEventListener(THREAD_EVENT, close); window.removeEventListener(MENU_OPEN_EVENT, open); };
  }, []);

  useEffect(() => {
    const wideScreen = window.matchMedia("(min-width: 921px)");
    const onResize = () => {
      if (wideScreen.matches) setSidebarOpen(false);
      else if (!sidebarOpen && sidebarRef.current?.contains(document.activeElement)) menuButtonRef.current?.focus();
      chrome?.onBellOpenChange(false);
    };
    wideScreen.addEventListener("change", onResize);
    return () => wideScreen.removeEventListener("change", onResize);
  }, [chrome, sidebarOpen]);

  if (!chrome) {
    return <main id="main" className="console-entry">
      <div className="console-entry-brand">
        <a className="console-entry-home" href="/" aria-label="포투런 홈으로 이동">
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

  function select(key: string, detail = 1) {
    // 닫힘 원점이 키보드일 때만 햄버거로 포커스를 되돌린다.
    sidebarViaKeyboard.current = isKeyboardActivation(detail);
    setSidebarOpen(false);
    navigation?.onChange(key);
  }

  const bell = (placement: typeof bellPlacement) => <NotificationBell items={chrome.notifications} unread={chrome.unread} busy={chrome.busy} open={chrome.bellOpen && bellPlacement === placement} hasMore={chrome.notificationsHasMore} loadingMore={chrome.notificationsLoadingMore} onLoadMore={chrome.onLoadMoreNotifications} onOpenChange={open => { if (open) setBellPlacement(placement); chrome.onBellOpenChange(open); }} onRead={chrome.onReadNotification} onOpen={chrome.onOpenNotification} />;
  const railIdentity = chrome.identityName?.trim() || chrome.userName;
  return <div className={`console${collapsed ? " collapsed" : ""}`}>
    <aside ref={sidebarRef} className={`console-sidebar${sidebarOpen ? " open" : ""}`} aria-label="콘솔 메뉴">
      <div className="console-brand-row">
        <a className="console-brand" href="/" aria-label="포투런 홈으로 이동">
          <Image src={logo} alt="" className="console-brand-logo" priority sizes="112px" />
        </a>
        {bell("panel")}
        <button type="button" className="console-collapse" aria-label="패널 접기" aria-pressed={collapsed} title="패널 접기" onClick={toggleCollapsed}>
          <svg width="18" height="18" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><rect x="3" y="4" width="14" height="12" rx="2" /><path d="M9 4v12" /><path d="m13.5 10-2 2 2 2" /></svg>
        </button>
      </div>
      {navigation ? <nav className={`console-nav${panel ? "" : " console-nav--fill"}`} aria-label={`${ROLE_LABEL[chrome.role]} 메뉴`}>
        {sections.map(section => <div className="console-nav-section" key={section.id}>
          <h2 className="visually-hidden">{section.label}</h2>
          {section.items.map((item, itemIndex) => {
            const active = navigation.value === item.key;
            const badge = item.key === "workspace" && chrome.unread > 0 ? chrome.unread : 0;
            return <button key={item.key} ref={section.id === "collab" && itemIndex === 0 ? firstNavButtonRef : undefined} type="button" className="console-nav-item" aria-current={active ? "page" : undefined} onClick={event => select(item.key, event.detail)}>
              <NavIcon tabKey={item.key} />
              <span>{item.label}</span>
              {badge > 0 ? <span className="console-nav-badge" aria-hidden="true">{badge > 9 ? "9+" : badge}</span> : null}
              {badge > 0 ? <span className="visually-hidden">, 읽지 않은 알림 {badge}개</span> : null}
            </button>;
          })}
        </div>)}
      </nav> : null}
      {panel ? <div className="console-panel-scroll">{panel}</div> : null}
      <AccountMenu chrome={chrome} navigation={navigation} menuOpen={menuOpen} onMenuOpenChange={setMenuOpen} onMenuTriggerDetail={detail => { menuViaKeyboard.current = isKeyboardActivation(detail); }} accountRef={accountRef} accountButtonRef={accountButtonRef} firstMenuItemRef={firstMenuItemRef} onSelect={select} />
    </aside>
    {navigation && role ? <nav className="console-rail" aria-label={`${ROLE_LABEL[role]} 빠른 메뉴`}>
      <button type="button" className="console-rail-button" aria-label="패널 펼치기" title="패널 펼치기" onClick={toggleCollapsed}>
        <svg width="19" height="19" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><rect x="3" y="4" width="14" height="12" rx="2" /><path d="M9 4v12" /><path d="m11.5 10 2 2-2 2" /></svg>
      </button>
      <button type="button" className="console-rail-button" aria-label="채팅 검색" title="채팅 검색" onClick={expandAndSearch}>
        <svg width="19" height="19" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round" aria-hidden="true"><circle cx="9" cy="9" r="5.2" /><path d="m13.2 13.2 3.3 3.3" /></svg>
      </button>
      {sections.flatMap(section => section.items).map(item => {
        const active = navigation.value === item.key;
        const badge = item.key === "workspace" && chrome.unread > 0 ? chrome.unread : 0;
        return <button key={item.key} type="button" className="console-rail-button" aria-label={item.label} title={item.label} aria-current={active ? "page" : undefined} onClick={event => select(item.key, event.detail)}>
          <NavIcon tabKey={item.key} />
          {badge > 0 ? <span className="console-rail-badge" aria-hidden="true">{badge > 9 ? "9+" : badge}</span> : null}
        </button>;
      })}
      <span className="console-rail-spacer" aria-hidden="true" />
      {bell("rail")}
      <button type="button" className="console-rail-avatar" aria-label="패널 펼치기" title={railIdentity} onClick={toggleCollapsed}>
        {chrome.avatarUrl ? <img className="console-avatar-photo" src={chrome.avatarUrl} alt="" width={34} height={34} /> : <span className="console-avatar" aria-hidden="true">{initials(railIdentity)}</span>}
      </button>
    </nav> : null}
    {sidebarOpen ? <button ref={scrimRef} type="button" className="console-scrim" aria-label="메뉴 닫기" onClick={event => { sidebarViaKeyboard.current = isKeyboardActivation(event.detail); setSidebarOpen(false); }} /> : null}
    <main id="main" className="console-main" inert={sidebarOpen}>
      <h1 className="visually-hidden">Porturun {ROLE_LABEL[chrome.role]} 콘솔</h1>
      <div className="console-mininav">
        <button type="button" ref={menuButtonRef} className="console-menu-button" aria-label="메뉴 열기" aria-expanded={sidebarOpen} onClick={event => { sidebarViaKeyboard.current = isKeyboardActivation(event.detail); setSidebarOpen(true); }}>
          <svg width="20" height="20" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round" aria-hidden="true"><path d="M3.5 5.5h13M3.5 10h13M3.5 14.5h13" /></svg>
        </button>
        {meta ? <span className="console-mininav-title">{meta.label}</span> : null}
        <div className="console-mininav-actions">
          {bell("mobile")}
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
export function SettingsGroups({ side, csrf, contact, userName, busy, onToggleEmail, onLogout, onLogoutEverywhere, onWithdraw }: {
  side: "business" | "creator";
  csrf: string;
  contact: { email: string; email_verified: boolean; email_enabled: boolean };
  userName: string;
  busy: boolean;
  onToggleEmail: (enabled: boolean) => void;
  onLogout: () => void;
  onLogoutEverywhere: () => void;
  onWithdraw: () => void;
}) {
  const [leaving, setLeaving] = useState(false);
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
      <div className="form-actions">
        <button className="button quiet" disabled={busy} onClick={onLogout}>로그아웃</button>
        <button className="button quiet" disabled={busy} onClick={onLogoutEverywhere}>모든 기기에서 로그아웃</button>
      </div>
      <p className="small-muted">로그아웃해도 카카오 로그인은 유지됩니다. 공용 기기에서는 카카오 계정에서도 로그아웃해 주세요.</p>
      <p className="small-muted">탈퇴하면 로그인·알림·연결 정보가 바로 삭제되고, 다시 가입하면 새 계정으로 시작합니다. 진행 중인 정산이 있으면 먼저 마무리해 주세요.</p>
      <div className="form-actions"><button className="button quiet" disabled={busy} onClick={() => setLeaving(true)}>탈퇴하기</button></div>
      <ConfirmDialog open={leaving} danger busy={busy} title="탈퇴할까요?" description="탈퇴는 즉시 확정됩니다. 연락처·알림·연결 정보는 바로 삭제되고, 캠페인·거래 기록은 5년간 보관됩니다." confirmLabel="탈퇴하기" onCancel={() => setLeaving(false)} onConfirm={() => { setLeaving(false); onWithdraw(); }} />
      <LegalNotice />
    </section>
  </div>;
}
