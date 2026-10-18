export type ConsoleRole = "creator" | "business";

export type ConsoleNavItem = {
  key: string;
  label: string;
  caption: string;
};

export type ConsoleNavSection = {
  id: string;
  label: string;
  items: ConsoleNavItem[];
};

export const CONSOLE_DEFAULT_TAB: Record<ConsoleRole, string> = {
  creator: "home",
  business: "workspace",
};

export const CONSOLE_NAV: Record<ConsoleRole, ConsoleNavSection[]> = {
  creator: [
    {
      id: "collab",
      label: "협업",
      items: [
        { key: "home", label: "홈", caption: "새로 확인된 PPL과 광고주 흐름" },
        { key: "market", label: "탐색", caption: "광고주를 탐색하고 협업 역제안" },
        { key: "workspace", label: "채팅", caption: "제안·협의 채팅방" },
        { key: "review", label: "검수", caption: "AI로 광고 영상·가이드라인 검수" },
        { key: "channel", label: "채널", caption: "조건·성과·시청자·연결 관리" },
      ],
    },
    {
      id: "settings",
      label: "설정",
      items: [{ key: "settings", label: "설정", caption: "알림·계정" }],
    },
  ],
  business: [
    {
      id: "collab",
      label: "협업",
      items: [
        { key: "workspace", label: "채팅", caption: "인플루언서와 협의 채팅방" },
        { key: "creators", label: "탐색", caption: "협업할 인플루언서를 탐색하고 제안" },
        { key: "review", label: "검수", caption: "AI로 광고 영상·가이드라인 검수" },
        { key: "company", label: "광고주 정보", caption: "기업 프로필·인증·담당자 정보" },
        { key: "credits", label: "크레딧", caption: "충전·사용·환불 내역" },
      ],
    },
    {
      id: "settings",
      label: "설정",
      items: [{ key: "settings", label: "설정", caption: "알림·계정" }],
    },
  ],
};

/**
 * 사이드바에는 노출하지 않지만 URL ?tab 값으로 허용하는 레거시 탭 키.
 * requests는 채팅으로 정규화된다.
 */
export const CONSOLE_HIDDEN_TABS: Record<ConsoleRole, string[]> = {
  creator: [],
  business: ["requests"],
};

export function consoleTabKeys(role: ConsoleRole): string[] {
  return CONSOLE_NAV[role].flatMap((section) => section.items.map((item) => item.key));
}

export function consoleAllowedKeys(role: ConsoleRole): string[] {
  return [...consoleTabKeys(role), ...CONSOLE_HIDDEN_TABS[role]];
}

export function isConsoleTab(role: ConsoleRole, key: string): boolean {
  return consoleTabKeys(role).includes(key);
}

export function consoleTabMeta(role: ConsoleRole, key: string): ConsoleNavItem | undefined {
  return CONSOLE_NAV[role].flatMap((section) => section.items).find((item) => item.key === key);
}

export const SELECTION_PARAMS = [
  "review",
  "thread",
  "chatView",
  "chatContext",
  "request",
  "opportunity",
  "advertiser",
  "creator",
];

export const TAB_SELECTION_PARAMS: Record<ConsoleRole, Record<string, string[]>> = {
  creator: {
    review: ["review"],
    home: ["advertiser"],
    market: ["opportunity", "advertiser"],
    workspace: ["thread", "chatContext"],
    channel: [],
    settings: [],
  },
  business: {
    review: ["review"],
    creators: ["creator"],
    workspace: ["thread", "chatContext"],
    company: [],
    credits: [],
    settings: [],
    requests: ["request"],
  },
};

export function pruneSelectionsForTab(url: URL, role: ConsoleRole, tab: string): boolean {
  const owned = TAB_SELECTION_PARAMS[role][tab] ?? [];
  let changed = false;
  for (const param of SELECTION_PARAMS) {
    if (!owned.includes(param) && url.searchParams.has(param)) {
      url.searchParams.delete(param);
      changed = true;
    }
  }
  return changed;
}
