import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

const globalsCss = readFileSync(new URL("../src/app/globals.css", import.meta.url), "utf8");
const consoleCss = readFileSync(new URL("../src/app/console.css", import.meta.url), "utf8");
const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const read = file => readFileSync(join(root, file), "utf8");

function ruleBlock(css, selector) {
  const match = css.match(new RegExp(`${selector.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}\\s*{([^}]*)}`));
  assert.ok(match, `${selector} 규칙이 없다`);
  return match[1];
}

function pixels(block, property) {
  const match = block.match(new RegExp(`${property}\\s*:\\s*(\\d+)px`));
  assert.ok(match, `${property} 값이 없다`);
  return Number(match[1]);
}

test("탐색 스크롤 여백이 모바일 최소 내비를 피한다", () => {
  const margin = pixels(ruleBlock(globalsCss, ".creator-market"), "scroll-margin-top");
  const mininav = pixels(ruleBlock(consoleCss, ".console-mininav"), "min-height");
  assert.ok(margin >= mininav + 8, `scroll-margin-top(${margin}px)이 최소 내비(${mininav}px)를 덮는다`);
});

test("프로그램 포커스 전용 요소에는 링을 그리지 않는다", () => {
  const block = ruleBlock(globalsCss, '[tabindex="-1"]:focus');
  assert.match(block, /outline\s*:\s*none/);
});

test("콘솔 셸은 상단바 없이 패널+메인 2영역으로 둔다", () => {
  const shell = read("src/components/app-shell.tsx");
  assert.doesNotMatch(shell, /console-topbar/);
  assert.doesNotMatch(consoleCss, /console-topbar/);
  assert.ok(shell.includes("console-mininav"), "모바일 최소 내비가 없다");
  assert.ok(shell.includes("console-panel-scroll"), "패널 스크롤 영역이 없다");
  assert.doesNotMatch(shell, /console-cta/);
  assert.doesNotMatch(consoleCss, /console-cta/);
  assert.doesNotMatch(shell, /console-rail/);
  assert.doesNotMatch(shell, /console-collapse/);
  assert.doesNotMatch(shell, /porturun:panel-collapsed/);
  assert.doesNotMatch(shell, /NotificationBell/);
  assert.doesNotMatch(consoleCss, /console-rail/);
  assert.doesNotMatch(consoleCss, /console-collapse/);
  assert.doesNotMatch(consoleCss, /\.console\.collapsed/);
  assert.doesNotMatch(consoleCss, /bell-button/);
  assert.doesNotMatch(consoleCss, /bell-panel/);
  assert.doesNotMatch(globalsCss, /\.bell-/);
  assert.doesNotMatch(globalsCss, /notification-open/);
  assert.match(shell, /panel\?: ReactNode/);
  assert.match(globalsCss, /\.chat-search input \{/);
  assert.match(globalsCss, /\.collaboration-workspace \{[^}]*display: flex;/);
  assert.match(globalsCss, /\.workspace-fold-toggle \{/);
  assert.match(globalsCss, /\.fold-chevron \{/);
  assert.match(globalsCss, /\.chat-pin \{/);
  const workspace = read("src/components/collaboration-workspace.tsx");
  assert.match(workspace, /export function ChatPanelList/);
  assert.match(workspace, /export function ChatMain/);
  assert.match(workspace, /export function useThreadId/);
  assert.match(workspace, /chat-panel ph-no-capture/);
  assert.match(workspace, /chat-main ph-no-capture/);
  assert.ok(workspace.includes("고정됨"), "고정 섹션이 없다");
  assert.ok(workspace.includes("@/lib/chat-pins"), "핀 저장 헬퍼 연결이 없다");
  for (const file of ["src/components/business-app.tsx", "src/components/creator-app.tsx"]) {
    const source = read(file);
    assert.ok(source.includes("ChatPanelList"), `${file}이 패널을 내리지 않는다`);
    assert.ok(source.includes("<ChatMain "), `${file}이 채팅 메인을 그리지 않는다`);
    assert.doesNotMatch(source, /CollaborationWorkspace/);
  }
});

test("드로어 구간의 채팅 목록 복귀는 목록을 실제로 보여준다", () => {
  const urlTab = read("src/components/use-url-tab.ts");
  const shell = read("src/components/app-shell.tsx");
  const workspace = read("src/components/collaboration-workspace.tsx");
  assert.match(urlTab, /MENU_OPEN_EVENT = "porturun:open-menu"/);
  assert.match(urlTab, /export function notifyMenuOpen/);
  assert.ok(shell.includes("MENU_OPEN_EVENT"), "셸이 목록 열기 이벤트를 듣지 않는다");
  assert.match(shell, /addEventListener\(MENU_OPEN_EVENT, open\)/);
  assert.ok(workspace.includes("notifyMenuOpen"), "채팅 메인이 목록 열기를 보내지 않는다");
  assert.match(workspace, /window\.history\.back\(\); notifyMenuOpen\(\)/);
  assert.match(workspace, /notifyThreadChange\(\);\s+notifyMenuOpen\(\);/);
  assert.match(workspace, /workspace-list-open/);
  assert.match(globalsCss, /\.workspace-list-open \{ display: inline-flex; \}/);
  assert.match(globalsCss, /@media \(min-width: 921px\) \{[\s\S]*?\.workspace-list-open \{ display: none; \}/);
  assert.match(globalsCss, /@media \(min-width: 921px\) \{[\s\S]*?\.workspace-mobile-back \{ display: none; \}/);
});

test("패널 상태와 무관하게 셸 레이아웃이 깨지지 않는다", () => {
  const shell = read("src/components/app-shell.tsx");
  assert.match(shell, /console-nav\$\{panel \? "" : " console-nav--fill"\}/);
  assert.match(consoleCss, /\.console-nav--fill \{\s+flex: 1;\s+\}/);
  assert.doesNotMatch(shell, /requestAnimationFrame\(/);
  assert.ok(shell.includes("searchFocusPending"), "채팅 검색 포커스 대기가 없다");
  assert.doesNotMatch(shell, /mininav-title">\{meta\.label\}<small>/);
  assert.doesNotMatch(consoleCss, /\.console-mininav-title small \{/);
  const workspace = read("src/components/collaboration-workspace.tsx");
  assert.match(workspace, /<h3 className="workspace-section-title">\{title\}<\/h3>/);
  assert.match(workspace, /addEventListener\("keydown", onEscapeCapture, true\)/);
  assert.match(workspace, /queryRef\.current = "";\s+setQuery\(""\)/);
});

test("채팅 메인 오류와 목록 복귀 버튼이 배치 구간에 맞는다", () => {
  const workspace = read("src/components/collaboration-workspace.tsx");
  assert.match(workspace, /workspace-main">\{error \? <div role="alert" className="notice">/);
  assert.match(globalsCss, /@media \(min-width: 901px\) \{[\s\S]*?\.market-layout \.market-back \{ display: none; \}/);
  assert.match(globalsCss, /\.phrase-menu > summary \{ list-style: none; padding-right: 26px; \}/);
});

test("사이드바 팝오버가 메인 콘텐츠 위로 올라온다", () => {
  assert.match(consoleCss, /@media \(min-width: 921px\) \{[\s\S]*?\.console-sidebar \{[\s\S]*?z-index: 30;/);
  assert.match(consoleCss, /\.console-menu \{[\s\S]*?z-index: 60;/);
});

test("목록·상세 전환 화면이 공용 스크롤 여백을 공유한다", () => {
  for (const file of ["discover-feed.tsx", "creator-discovery.tsx", "business-requests.tsx"]) {
    const source = readFileSync(new URL(`../src/components/${file}`, import.meta.url), "utf8");
    assert.ok(source.includes("creator-market"), `${file}이 공용 섹션 클래스를 쓰지 않는다`);
    assert.ok(source.includes("createSkipFirstRun"), `${file}이 마운트 스크롤 가드를 쓰지 않는다`);
  }
});
