"use client";

import { useEffect, useId, useRef, useState, type ReactNode, type RefObject } from "react";
import { guardNavigation, useGuardedHistory } from "./use-unsaved-changes";
import { Placeholder } from "./loading-state";
import { IdentityAvatar } from "./identity-avatar";
import { Brand } from "@/components/brand";
import {
  CONSOLE_NAV,
  consoleAllowedKeys,
  consoleTabMeta,
  type ConsoleRole,
} from "@/lib/console-nav";
import { isKeyboardActivation } from "@/lib/focus-origin";
import { consumeNoticeParam } from "@/lib/url-notice";
import { MENU_OPEN_EVENT, THREAD_EVENT } from "./use-url-tab";
import { AnchoredPopover } from "./anchored-popover";
import { ConsoleContextHost } from "./console-context-host";

export const APP_TAB_KEYS: Record<ConsoleRole, string[]> = {
  creator: consoleAllowedKeys("creator"),
  business: consoleAllowedKeys("business"),
};

const ROLE_LABEL: Record<ConsoleRole, string> = { creator: "인플루언서", business: "광고주" };
// The public beta leads with video review; PPL discovery stays reachable by URL only.
const PREVIEW_HIDDEN_TABS = new Set(["home", "market", "creators"]);

function NavIcon({ tabKey }: { tabKey: string }) {
  const common = {
    width: 19,
    height: 19,
    viewBox: "0 0 20 20",
    fill: "none",
    stroke: "currentColor",
    strokeWidth: 1.7,
    strokeLinecap: "round",
    strokeLinejoin: "round",
    "aria-hidden": true,
  } as const;
  switch (tabKey) {
    case "review":
      return (
        <svg {...common}>
          <path d="m10 2 2.2 5.8L18 10l-5.8 2.2L10 18l-2.2-5.8L2 10l5.8-2.2Z" />
          <path d="M16 2v4M14 4h4" />
        </svg>
      );
    case "home":
      return (
        <svg {...common}>
          <path d="M3.5 9 10 3.8 16.5 9v6.7a1.3 1.3 0 0 1-1.3 1.3H4.8a1.3 1.3 0 0 1-1.3-1.3Z" />
          <path d="M8 17v-4.6h4V17" />
        </svg>
      );
    case "workspace":
      return (
        <svg {...common}>
          <path d="M3 5.5A2.5 2.5 0 0 1 5.5 3h9A2.5 2.5 0 0 1 17 5.5v5a2.5 2.5 0 0 1-2.5 2.5H8l-3.4 2.8a.6.6 0 0 1-1-1L4.6 13H3.6A2.6 2.6 0 0 1 3 10.5Z" />
        </svg>
      );
    case "requests":
      return (
        <svg {...common}>
          <rect x="5" y="3" width="10" height="14" rx="1.6" />
          <path d="M8 7.5h4M8 10.2h4M8 12.8h2.6" />
        </svg>
      );
    case "market":
    case "creators":
      return (
        <svg {...common}>
          <circle cx="10" cy="10" r="7.2" />
          <path d="m13.6 6.4-2.3 4.9-4.9 2.3 2.3-4.9Z" />
        </svg>
      );
    case "channel":
      return (
        <svg {...common}>
          <path d="M3 17h14" />
          <path d="M6.2 17v-3.4M10 17v-6M13.8 17V8.6" />
        </svg>
      );
    case "company":
      return (
        <svg {...common}>
          <rect x="4" y="3.5" width="12" height="13" rx="1.6" />
          <path d="M7.6 7h1.2M11.2 7h1.2M7.6 9.8h1.2M11.2 9.8h1.2" />
          <path d="M8.6 16.5v-3h2.8v3" />
        </svg>
      );
    case "settings":
      return (
        <svg {...common}>
          <circle cx="10" cy="10" r="5" />
          <g fill="currentColor" stroke="none">
            <rect x="9.1" y="2.5" width="1.8" height="2.6" rx="0.6" />
            <rect x="9.1" y="2.5" width="1.8" height="2.6" rx="0.6" transform="rotate(45 10 10)" />
            <rect x="9.1" y="2.5" width="1.8" height="2.6" rx="0.6" transform="rotate(90 10 10)" />
            <rect x="9.1" y="2.5" width="1.8" height="2.6" rx="0.6" transform="rotate(135 10 10)" />
            <rect x="9.1" y="2.5" width="1.8" height="2.6" rx="0.6" transform="rotate(180 10 10)" />
            <rect x="9.1" y="2.5" width="1.8" height="2.6" rx="0.6" transform="rotate(225 10 10)" />
            <rect x="9.1" y="2.5" width="1.8" height="2.6" rx="0.6" transform="rotate(270 10 10)" />
            <rect x="9.1" y="2.5" width="1.8" height="2.6" rx="0.6" transform="rotate(315 10 10)" />
          </g>
          <circle cx="10" cy="10" r="1.7" />
        </svg>
      );
    default:
      return (
        <svg {...common}>
          <circle cx="10" cy="10" r="2.6" />
          <path d="M10 2.8v2M10 15.2v2M2.8 10h2M15.2 10h2M4.9 4.9l1.4 1.4M13.7 13.7l1.4 1.4M15.1 4.9l-1.4 1.4M6.3 13.7l-1.4 1.4" />
        </svg>
      );
  }
}

type AppChrome = {
  preview?: boolean;
  role: ConsoleRole;
  userName: string;
  identityName?: string;
  identityLoading?: boolean;
  avatarUrl?: string;
  busy: boolean;
  ready?: boolean;
  onLogout: () => void;
  navigation?: { value: string; onChange: (key: string) => void };
};

function AccountMenu({
  chrome,
  navigation,
  menuOpen,
  onMenuOpenChange,
  onMenuTriggerDetail,
  accountRef,
  accountMenuRef,
  accountButtonRef,
  onSelect,
}: {
  chrome: AppChrome;
  navigation: AppChrome["navigation"];
  menuOpen: boolean;
  onMenuOpenChange: (open: boolean) => void;
  onMenuTriggerDetail: (detail: number, edge?: "first" | "last") => void;
  accountRef: RefObject<HTMLDivElement | null>;
  accountMenuRef: RefObject<HTMLDivElement | null>;
  accountButtonRef: RefObject<HTMLButtonElement | null>;
  onSelect: (key: string, detail: number) => void;
}) {
  const identityLoading = chrome.identityLoading || chrome.ready === false;
  const identity = chrome.identityName?.trim() || chrome.userName;
  const detail = identity === chrome.userName ? ROLE_LABEL[chrome.role] : chrome.userName;
  const menuId = useId();
  return (
    <div className="console-account" ref={accountRef}>
      {menuOpen ? (
        <AnchoredPopover
          anchor={accountRef}
          className="console-menu"
          role="menu"
          id={menuId}
          label="계정 메뉴"
          onDismiss={() => onMenuOpenChange(false)}
        >
          <div ref={accountMenuRef} className="console-menu-items">
            {navigation ? (
              <button
                type="button"
                role="menuitem"
                tabIndex={-1}
                className="console-menu-item"
                onClick={(event) => {
                  onMenuOpenChange(false);
                  if (isKeyboardActivation(event.detail)) accountButtonRef.current?.focus();
                  onSelect("settings", event.detail);
                }}
              >
                설정
              </button>
            ) : null}
            <button
              type="button"
              role="menuitem"
              tabIndex={-1}
              className="console-menu-item"
              disabled={chrome.busy}
              onClick={() => guardNavigation(chrome.onLogout)}
            >
              로그아웃
            </button>
          </div>
        </AnchoredPopover>
      ) : null}
      <button
        ref={accountButtonRef}
        type="button"
        className="console-account-trigger"
        disabled={chrome.ready === false}
        aria-haspopup="menu"
        aria-label={identityLoading ? "계정 정보를 불러오는 중" : undefined}
        aria-expanded={menuOpen}
        aria-controls={menuOpen ? menuId : undefined}
        onKeyDown={(event) => {
          if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
          event.preventDefault();
          onMenuTriggerDetail(0, event.key === "ArrowUp" ? "last" : "first");
          onMenuOpenChange(true);
        }}
        onClick={(event) => {
          onMenuTriggerDetail(event.detail);
          onMenuOpenChange(!menuOpen);
        }}
      >
        {identityLoading ? (
          <span
            className="identity-avatar identity-avatar--compact console-identity-avatar account-identity-placeholder skeleton-block"
            aria-hidden="true"
          />
        ) : (
          <IdentityAvatar
            variant="compact"
            className="console-identity-avatar"
            src={chrome.avatarUrl}
            name={identity}
            company={chrome.role === "business"}
          />
        )}
        <span className="console-user-name">
          <span className="console-account-name">
            {identityLoading ? <Placeholder /> : identity}
          </span>
          <small>{identityLoading ? ROLE_LABEL[chrome.role] : detail}</small>
        </span>
        <svg
          className="console-account-chevron"
          width="16"
          height="16"
          viewBox="0 0 20 20"
          fill="none"
          stroke="currentColor"
          strokeWidth={1.8}
          strokeLinecap="round"
          strokeLinejoin="round"
          aria-hidden="true"
        >
          <path d="m5 12.5 5-5 5 5" />
        </svg>
      </button>
    </div>
  );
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
  return (
    <main id="main" className="session-loading">
      {error ? (
        <div role="alert">
          <p>{error}</p>
          <div className="session-loading-actions">
            <button type="button" className="button quiet" onClick={() => window.location.reload()}>
              다시 시도
            </button>
            <a className="button quiet" href="/">
              홈으로
            </a>
          </div>
        </div>
      ) : (
        <p role="status">{label}</p>
      )}
    </main>
  );
}

export function AppShell({
  alert,
  status,
  chrome,
  panel,
  contextFallback,
  children,
  mainHomeUrl,
  mobileHeader,
  scenePair,
}: {
  mainHomeUrl: string;
  scenePair?: { home: string; role: ConsoleRole };
  /** undefined는 기본 메뉴 헤더, false는 본문의 헤더를 사용한다. */
  mobileHeader?: ReactNode;
  alert?: string;
  status?: string;
  chrome?: AppChrome;
  panel?: ReactNode;
  contextFallback?: ReactNode;
  children: ReactNode;
}) {
  useGuardedHistory(chrome?.role === "business" ? "advertiser" : chrome?.role);
  const [interactive, setInteractive] = useState(false);
  useEffect(() => {
    setInteractive(true);
  }, []);
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const menuButtonRef = useRef<HTMLButtonElement>(null);
  const sidebarRef = useRef<HTMLElement>(null);
  const scrimRef = useRef<HTMLButtonElement>(null);
  const firstNavButtonRef = useRef<HTMLButtonElement>(null);
  const wasOpen = useRef(false);
  const sidebarViaKeyboard = useRef(false);
  const [menuOpen, setMenuOpen] = useState(false);
  const menuViaKeyboard = useRef<"first" | "last" | null>(null);
  const accountRef = useRef<HTMLDivElement>(null);
  const accountMenuRef = useRef<HTMLDivElement>(null);
  const accountButtonRef = useRef<HTMLButtonElement>(null);
  const navigation = chrome?.navigation;
  const role = chrome?.role;
  const sections = role
    ? CONSOLE_NAV[role]
        .filter((section) => section.id !== "settings")
        .map((section) =>
          chrome?.preview
            ? {
                ...section,
                items: section.items
                  .filter((item) => !PREVIEW_HIDDEN_TABS.has(item.key))
                  .sort((a, b) => Number(b.key === "review") - Number(a.key === "review")),
              }
            : section,
        )
    : [];
  const meta = role && navigation ? consoleTabMeta(role, navigation.value) : undefined;
  const searchFocusPending = useRef(false);
  const [contextHost, setContextHost] = useState<HTMLElement | null>(null);
  const contextRoute = (
    chrome?.preview
      ? ["home", "market", "review"]
      : ["home", "workspace", "market", "creators", "review"]
  ).includes(navigation?.value || "");

  function focusChatSearch() {
    searchFocusPending.current = true;
    if (window.matchMedia("(max-width: 920px)").matches) {
      sidebarViaKeyboard.current = false;
      setSidebarOpen(true);
    }
    if (!window.matchMedia("(max-width: 920px)").matches || sidebarOpen) {
      searchFocusPending.current = false;
      sidebarRef.current?.querySelector<HTMLInputElement>(".chat-search input")?.focus();
    }
  }

  useEffect(() => {
    if (!searchFocusPending.current) return;
    if (window.matchMedia("(max-width: 920px)").matches && !sidebarOpen) return;
    searchFocusPending.current = false;
    sidebarRef.current?.querySelector<HTMLInputElement>(".chat-search input")?.focus();
  }, [sidebarOpen]);

  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if (
        !panel ||
        !(event.metaKey || event.ctrlKey) ||
        event.shiftKey ||
        event.altKey ||
        event.key.toLowerCase() !== "k"
      )
        return;
      const target = event.target as HTMLElement | null;
      if (target?.closest('input, textarea, [contenteditable="true"], dialog[open]')) return;
      event.preventDefault();
      focusChatSearch();
    }
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  });

  useEffect(() => {
    if (!sidebarOpen || window.matchMedia("(min-width: 921px)").matches) return;
    const previous = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      document.body.style.overflow = previous;
    };
  }, [sidebarOpen]);

  useEffect(() => {
    if (!sidebarOpen) return;
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        if (menuOpen) return;
        sidebarViaKeyboard.current = true;
        setSidebarOpen(false);
        return;
      }
      if (event.key !== "Tab") return;
      const sidebarItems = Array.from(
        sidebarRef.current?.querySelectorAll<HTMLElement>(
          "a[href], button:not([disabled]), input:not([disabled]), textarea:not([disabled]), select:not([disabled])",
        ) || [],
      );
      const accountItems = Array.from(
        accountMenuRef.current?.querySelectorAll<HTMLButtonElement>("button:not(:disabled)") || [],
      );
      const items = [
        ...sidebarItems,
        ...accountItems,
        ...(scrimRef.current ? [scrimRef.current] : []),
      ].filter(
        (item) =>
          item.getClientRects().length > 0 && getComputedStyle(item).visibility !== "hidden",
      );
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
  }, [sidebarOpen, menuOpen]);

  // 드로어·메뉴의 자동 포커스는 키보드 조작 때만 수행한다. 터치·마우스로 열 때
  // 포인터로 열 때는 불필요한 포커스 이동으로 현재 작업 위치를 바꾸지 않는다.
  useEffect(() => {
    if (sidebarOpen && sidebarViaKeyboard.current) firstNavButtonRef.current?.focus();
  }, [sidebarOpen]);

  useEffect(() => {
    if (wasOpen.current && !sidebarOpen) {
      if (sidebarViaKeyboard.current)
        (
          menuButtonRef.current || document.querySelector<HTMLButtonElement>(".chat-menu-trigger")
        )?.focus();
      else if (sidebarRef.current?.contains(document.activeElement))
        (document.activeElement as HTMLElement).blur();
      sidebarViaKeyboard.current = false;
    }
    wasOpen.current = sidebarOpen;
  }, [sidebarOpen]);

  useEffect(() => {
    if (menuOpen) {
      if (menuViaKeyboard.current) {
        const items =
          accountMenuRef.current?.querySelectorAll<HTMLButtonElement>("button:not(:disabled)");
        const item = menuViaKeyboard.current === "last" ? items?.[items.length - 1] : items?.[0];
        item?.focus({ preventScroll: true });
      }
    } else {
      menuViaKeyboard.current = null;
    }
  }, [menuOpen]);

  // 패널에서 방을 고르면 모바일 드로어를 닫는다. 데스크톱 고정 패널에는 영향이 없다.
  // 채팅 메인의 목록 복귀는 반대로 드로어를 열어 방 목록을 보여준다.
  useEffect(() => {
    function close() {
      setSidebarOpen(false);
    }
    function open(event: Event) {
      sidebarViaKeyboard.current =
        (event as CustomEvent<{ keyboard: boolean }>).detail?.keyboard === true;
      setSidebarOpen(true);
    }
    window.addEventListener(THREAD_EVENT, close);
    window.addEventListener(MENU_OPEN_EVENT, open);
    return () => {
      window.removeEventListener(THREAD_EVENT, close);
      window.removeEventListener(MENU_OPEN_EVENT, open);
    };
  }, []);

  useEffect(() => {
    const wideScreen = window.matchMedia("(min-width: 921px)");
    const onResize = () => {
      if (wideScreen.matches) setSidebarOpen(false);
      else if (!sidebarOpen && sidebarRef.current?.contains(document.activeElement))
        menuButtonRef.current?.focus();
    };
    wideScreen.addEventListener("change", onResize);
    return () => wideScreen.removeEventListener("change", onResize);
  }, [sidebarOpen]);

  if (!chrome) {
    return (
      <main id="main" className="console-entry">
        <div className="console-entry-brand">
          <a
            className="console-entry-home"
            href={`${mainHomeUrl}/`}
            aria-label="포투런 홈으로 이동"
          >
            <Brand variant="wordmark" className="console-entry-logo" decorative priority />
          </a>
        </div>
        <div className="console-entry-body">
          {alert ? (
            <div role="alert" className="notice">
              {alert}
            </div>
          ) : null}
          {status ? (
            <div role="status" className="success-notice">
              {status}
            </div>
          ) : null}
          {children}
        </div>
      </main>
    );
  }

  const consoleRoleLabel = ROLE_LABEL[scenePair?.role ?? chrome.role];

  function select(key: string, detail = 1) {
    // 닫힘 원점이 키보드일 때만 햄버거로 포커스를 되돌린다.
    sidebarViaKeyboard.current = isKeyboardActivation(detail);
    setSidebarOpen(false);
    navigation?.onChange(key);
  }

  return (
    <ConsoleContextHost value={contextHost}>
      <div
        className={`console${contextRoute ? " console--with-context" : ""}`}
        data-console-role={chrome.role}
      >
        <aside
          ref={sidebarRef}
          className={`console-sidebar${sidebarOpen ? " open" : ""}`}
          aria-label="콘솔 메뉴"
        >
          <div className="console-brand-row">
            <a
              className="console-brand"
              href={scenePair?.home ?? "/"}
              aria-label="서비스 홈으로 이동"
            >
              {scenePair ? (
                <strong>씬페어</strong>
              ) : (
                <Brand variant="wordmark" className="console-brand-logo" decorative priority />
              )}
            </a>
          </div>
          {navigation ? (
            <nav
              className={`console-nav${panel ? "" : " console-nav--fill"}`}
              aria-label={`${consoleRoleLabel} 메뉴`}
            >
              {sections.map((section) => (
                <div className="console-nav-section" key={section.id}>
                  <h2 className="visually-hidden">{section.label}</h2>
                  {section.items.map((item, itemIndex) => {
                    const active = navigation.value === item.key;
                    return (
                      <button
                        key={item.key}
                        ref={
                          section.id === "collab" && itemIndex === 0 ? firstNavButtonRef : undefined
                        }
                        type="button"
                        disabled={!interactive || chrome.ready === false}
                        className="console-nav-item"
                        aria-current={active ? "page" : undefined}
                        onClick={(event) => select(item.key, event.detail)}
                      >
                        <NavIcon tabKey={item.key} />
                        <span>{item.label}</span>
                        {chrome.preview && !["home", "market", "review"].includes(item.key) ? (
                          <span className="beta-nav-label">준비 중</span>
                        ) : null}
                      </button>
                    );
                  })}
                </div>
              ))}
            </nav>
          ) : null}
          {panel ? <div className="console-panel-scroll">{panel}</div> : null}
          {chrome.preview ? (
            <div className="beta-sidebar-footer">
              <span>공개 베타 · 둘러보는 중</span>
              <a href="/privacy">개인정보처리방침</a>
            </div>
          ) : (
            <AccountMenu
              chrome={interactive ? chrome : { ...chrome, ready: false }}
              navigation={navigation}
              menuOpen={menuOpen}
              onMenuOpenChange={setMenuOpen}
              onMenuTriggerDetail={(detail, edge = "first") => {
                menuViaKeyboard.current = isKeyboardActivation(detail) ? edge : null;
              }}
              accountRef={accountRef}
              accountMenuRef={accountMenuRef}
              accountButtonRef={accountButtonRef}
              onSelect={select}
            />
          )}
        </aside>
        {sidebarOpen ? (
          <button
            ref={scrimRef}
            type="button"
            className="console-scrim"
            aria-label="메뉴 닫기"
            onClick={(event) => {
              sidebarViaKeyboard.current = isKeyboardActivation(event.detail);
              setSidebarOpen(false);
            }}
          />
        ) : null}
        <main id="main" className="console-main" inert={sidebarOpen}>
          <h1 className="visually-hidden">
            {scenePair ? "씬페어" : "Porturun"} {consoleRoleLabel} 콘솔
          </h1>
          {mobileHeader === undefined ? (
            <div className="console-mininav">
              <button
                type="button"
                disabled={!interactive}
                ref={menuButtonRef}
                className="console-menu-button"
                aria-label="메뉴 열기"
                aria-expanded={sidebarOpen}
                onClick={(event) => {
                  sidebarViaKeyboard.current = isKeyboardActivation(event.detail);
                  setSidebarOpen(true);
                }}
              >
                <svg
                  width="20"
                  height="20"
                  viewBox="0 0 20 20"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth={1.8}
                  strokeLinecap="round"
                  aria-hidden="true"
                >
                  <path d="M3.5 5.5h13M3.5 10h13M3.5 14.5h13" />
                </svg>
              </button>
              {meta ? <span className="console-mininav-title">{meta.label}</span> : null}
            </div>
          ) : (
            mobileHeader
          )}
          <div className="console-content console-content--uniform">
            {alert ? (
              <div role="alert" className="notice">
                {alert}
              </div>
            ) : null}
            {status ? (
              <div role="status" className="success-notice">
                {status}
              </div>
            ) : null}
            {children}
          </div>
        </main>
        <aside
          className="console-context-rail"
          aria-label="우측 업무 패널"
          inert={sidebarOpen}
          ref={setContextHost}
        >
          {contextRoute && contextFallback ? (
            <div className="console-context-fallback" aria-hidden="true" inert>
              {contextFallback}
            </div>
          ) : null}
        </aside>
      </div>
    </ConsoleContextHost>
  );
}
