/** 사이드바 우선 콘솔의 역할별 내비게이션 정의. React 없이 동작하는 순수 데이터다. */

export type ConsoleRole = "creator" | "business";

export type ConsoleNavItem = {
  /** 탭 키. URL ?tab 값과 1:1로 대응한다. */
  key: string;
  label: string;
  caption: string;
};

export type ConsoleNavSection = {
  id: string;
  label: string;
  items: ConsoleNavItem[];
};

/** 역할별 랜딩 탭. 사이드바 첫 항목과 일치시킨다. 인플루언서는 PPL 흐름을 보는 홈에서 시작한다. */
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

/** 역할의 탭 키 목록을 사이드바 순서대로 반환한다. */
export function consoleTabKeys(role: ConsoleRole): string[] {
  return CONSOLE_NAV[role].flatMap((section) => section.items.map((item) => item.key));
}

/** URL ?tab 값으로 허용하는 키 목록. 히든 레거시 키를 포함한다. */
export function consoleAllowedKeys(role: ConsoleRole): string[] {
  return [...consoleTabKeys(role), ...CONSOLE_HIDDEN_TABS[role]];
}

/** 탭 키가 역할의 내비게이션에 속하는지 확인한다. */
export function isConsoleTab(role: ConsoleRole, key: string): boolean {
  return consoleTabKeys(role).includes(key);
}

/** 모바일 최소 내비 제목에 쓰는 탭 메타데이터를 찾는다. */
export function consoleTabMeta(role: ConsoleRole, key: string): ConsoleNavItem | undefined {
  return CONSOLE_NAV[role].flatMap((section) => section.items).find((item) => item.key === key);
}

/** 선택 파라미터. 특정 엔티티를 가리키며 소유 탭을 벗어나면 삭제한다. */
export const SELECTION_PARAMS = [
  "thread",
  "chatView",
  "request",
  "opportunity",
  "advertiser",
  "creator",
];

/** 탭이 소유하는 선택 파라미터. 여기에 없는 선택은 탭 전환 시 삭제한다. */
export const TAB_SELECTION_PARAMS: Record<ConsoleRole, Record<string, string[]>> = {
  creator: {
    home: ["advertiser"],
    market: ["opportunity", "advertiser"],
    workspace: ["thread"],
    channel: [],
    settings: [],
  },
  business: {
    creators: ["creator"],
    workspace: ["thread"],
    company: [],
    credits: [],
    settings: [],
    requests: ["request"],
  },
};

/** 대상 탭이 소유하지 않은 선택 파라미터를 URL에서 지운다. 바뀐 경우 true. */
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
