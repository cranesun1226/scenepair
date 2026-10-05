"use client";

import { createContext, useContext, type ReactNode } from "react";
import dynamic from "next/dynamic";
import type { BusinessSession } from "@/lib/matching-api";
import type { CreatorSession } from "@/lib/creator-api";
import { needsSignupCompletion } from "@/lib/signup-routing";
import { SignupRedirect } from "./signup-completion";
import { CONSOLE_DEFAULT_TAB, consoleAllowedKeys, type ConsoleRole } from "@/lib/console-nav";
import { AppShell, SessionLoading } from "./app-shell";
import { ChatSidebarLoading, ConsolePanelLoading } from "./console-loading";

const ConsoleLoadingContext = createContext<ReactNode>(null);
function ConsoleLoading() {
  return useContext(ConsoleLoadingContext);
}
const Business = dynamic(() => import("./business-app").then((m) => m.BusinessApp), {
  loading: ConsoleLoading,
});
const Creator = dynamic(() => import("./creator-app").then((m) => m.CreatorApp), {
  loading: ConsoleLoading,
});

/** Only a verified server session may expose the console shell while its code loads. */
function ConsoleStartupLoading({
  role,
  tab,
  sub,
  userName,
  identityName,
  mainHomeUrl,
}: {
  role: ConsoleRole;
  tab?: string;
  sub?: string;
  userName: string;
  identityName?: string;
  mainHomeUrl: string;
}) {
  const selected = tab && consoleAllowedKeys(role).includes(tab) ? tab : CONSOLE_DEFAULT_TAB[role];
  return (
    <AppShell
      mainHomeUrl={mainHomeUrl}
      chrome={{
        role,
        ready: false,
        userName,
        identityName,
        busy: false,
        onLogout: () => {},
        navigation: { value: selected, onChange: () => {} },
      }}
      panel={selected === "workspace" ? <ChatSidebarLoading /> : undefined}
    >
      <ConsolePanelLoading side={role} tab={selected} sub={sub} />
    </AppShell>
  );
}

export function BusinessConsole(props: {
  initialSession?: BusinessSession;
  initialTab?: string;
  notice?: string;
  mainHomeUrl: string;
}) {
  const session = props.initialSession;
  if (needsSignupCompletion(session)) return <SignupRedirect />;
  const fallback =
    session?.user && session.business?.verified && !session.business.needs_onboarding ? (
      <ConsoleStartupLoading
        role="business"
        tab={props.initialTab}
        userName={session.user.name}
        identityName={session.business.name}
        mainHomeUrl={props.mainHomeUrl}
      />
    ) : (
      <SessionLoading label="광고주 콘솔을 불러오고 있습니다…" />
    );
  return (
    <ConsoleLoadingContext.Provider value={fallback}>
      <Business key={session?.csrf_token || "session-pending"} {...props} />
    </ConsoleLoadingContext.Provider>
  );
}

export function CreatorConsole(props: {
  initialSession?: CreatorSession;
  initialTab?: string;
  initialChannelTab?: string;
  notice?: string;
  mainHomeUrl: string;
  connecting?: boolean;
}) {
  const session = props.initialSession;
  if (needsSignupCompletion(session)) return <SignupRedirect />;
  const fallback =
    session?.user &&
    session.verified &&
    session.matching_onboarded &&
    session.matching_setup &&
    !props.connecting ? (
      <ConsoleStartupLoading
        role="creator"
        tab={props.initialTab}
        sub={props.initialChannelTab}
        userName={session.user.name}
        mainHomeUrl={props.mainHomeUrl}
      />
    ) : (
      <SessionLoading label="인플루언서 콘솔을 불러오고 있습니다…" />
    );
  return (
    <ConsoleLoadingContext.Provider value={fallback}>
      <Creator key={session?.csrf_token || "session-pending"} {...props} />
    </ConsoleLoadingContext.Provider>
  );
}
