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

export const CONSOLE_DEFAULT_TAB = "overview";

export const CONSOLE_NAV: Record<ConsoleRole, ConsoleNavSection[]> = {
  creator: [
    {
      id: "collab", label: "협업", items: [
        { key: "overview", label: "개요", caption: "시작 가이드와 협업 현황" },
        { key: "workspace", label: "채팅", caption: "제안·협의 채팅방" },
        { key: "market", label: "지원", caption: "공개 캠페인을 둘러보고 바로 지원" },
      ],
    },
    {
      id: "manage", label: "관리", items: [
        { key: "channel", label: "채널", caption: "조건·성과·시청자·연결 관리" },
        { key: "settings", label: "설정", caption: "알림·차단·계정" },
      ],
    },
  ],
  business: [
    {
      id: "collab", label: "협업", items: [
        { key: "overview", label: "개요", caption: "시작 가이드와 협업 현황" },
        { key: "workspace", label: "채팅", caption: "크리에이터와 협의 채팅방" },
        { key: "requests", label: "의뢰", caption: "의뢰별 지원자와 상담 관리" },
        { key: "creators", label: "섭외", caption: "조건에 맞는 크리에이터를 직접 섭외" },
      ],
    },
    {
      id: "manage", label: "관리", items: [
        { key: "company", label: "기업", caption: "기업 정보·인증 관리" },
        { key: "settings", label: "설정", caption: "알림·차단·계정" },
      ],
    },
  ],
};

/** 역할의 탭 키 목록을 사이드바 순서대로 반환한다. */
export function consoleTabKeys(role: ConsoleRole): string[] {
  return CONSOLE_NAV[role].flatMap(section => section.items.map(item => item.key));
}

/** 탭 키가 역할의 내비게이션에 속하는지 확인한다. */
export function isConsoleTab(role: ConsoleRole, key: string): boolean {
  return consoleTabKeys(role).includes(key);
}

/** 상단 바와 문서 제목에 쓰는 탭 메타데이터를 찾는다. */
export function consoleTabMeta(role: ConsoleRole, key: string): ConsoleNavItem | undefined {
  return CONSOLE_NAV[role].flatMap(section => section.items).find(item => item.key === key);
}
