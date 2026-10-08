import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const read = (file) => readFileSync(join(root, file), "utf8");

const globalsCss = read("src/app/globals.css");
const chatCss = read("src/app/chat.css");
const consoleCss = read("src/app/console.css");
const tokensCss = read("src/app/tokens.css");

test("협업 공간·대화방은 모바일 우선으로 쌓인다", () => {
  assert.match(
    globalsCss,
    /\.collaboration-workspace\s+\{\s+position:\s+relative;\s+display:\s+flex;/,
  );
  assert.match(chatCss, /\.chat-overview-return\s+\{/);
  assert.match(
    chatCss,
    /\.room-composer\s+\{[^}]*grid-template-columns:\s+44px\s+minmax\(0,\s+1fr\)\s+44px;/,
  );
  assert.match(
    globalsCss,
    /\.comment-row\s+\{\s+display:\s+grid;\s+grid-template-columns:\s+1fr\s+1fr;/,
  );
  assert.match(globalsCss, /\.stepper\s+li\s+\{\s+flex:\s+0\s+0\s+auto;/);
  assert.match(globalsCss, /\.room-bubble\s+\{[^}]*max-width:\s+92%;/);
  assert.match(
    globalsCss,
    /@media\s+\(min-width:\s+641px\)\s+\{[\s\S]*?\.room-bubble\s+\{\s+max-width:\s+78%;/,
  );
});

test("협업 선택자는 하드코딩 색 대신 토큰을 쓴다", () => {
  for (const token of ["--line", "--surface"]) {
    assert.ok(tokensCss.includes(token), `${token} 토큰이 없다`);
  }
  assert.match(globalsCss, /\.room-bubble\.mine\s+\{[^}]*background:\s+var\(--neutral-soft\);/);
  assert.match(chatCss, /\.room-composer\s+\{[^}]*border:\s+1px\s+solid\s+var\(--line-strong\);/);
  assert.match(globalsCss, /\.workspace-next-action\s+\{[^}]*background:\s+var\(--surface\);/);
  assert.match(globalsCss, /\.schedule-proposal\s+\{[^}]*border:\s+1px\s+solid\s+var\(--line\);/);
  assert.match(globalsCss, /\.consultation-intro\s+\{[^}]*background:\s+var\(--surface\);/);
  assert.match(globalsCss, /\.room-messages\s+\.empty-state\s+\{/);
  assert.doesNotMatch(globalsCss, /📎/);
  assert.doesNotMatch(globalsCss, /\.room-card\s+\{[^}]*border-left-width/);
});

test("콘솔 셸은 모바일 우선으로 쌓이고 토큰을 쓴다", () => {
  assert.match(consoleCss, /\.console\s+\{[^}]*grid-template-columns:\s+minmax\(0,\s+1fr\);/);
  assert.match(
    consoleCss,
    /@media\s+\(min-width:\s+921px\)\s+\{[\s\S]*?\.console\s+\{[\s\S]*?grid-template-columns:\s+248px\s+minmax\(0,\s+1fr\);/,
  );
  assert.match(consoleCss, /\.console-sidebar\s+\{[^}]*position:\s+fixed;/);
  assert.match(consoleCss, /\.console-menu-button\s+\{[^}]*display:\s+inline-flex;/);
  assert.match(consoleCss, /\.console-mininav\s+\{[^}]*background:\s+var\(--surface\);/);
  assert.match(consoleCss, /\.console-scrim\s+\{[^}]*background:\s+var\(--overlay\);/);
  assert.match(
    consoleCss,
    /\.console-nav-item:hover\s+\{[^}]*background:\s+var\(--neutral-soft\);/,
  );
  // 셸은 위의 기본·min-width 규칙으로 검증한다. 개별 콘텐츠는 좁은 화면 보정을 허용한다.
  assert.doesNotMatch(consoleCss, /#[0-9a-fA-F]{3,8}\b/);
});

test("문서 페이지는 모바일 우선 타이포그래피를 쓴다", () => {
  assert.match(
    globalsCss,
    /\.document-page\s+\{\s+max-width:\s+760px;\s+padding-block:\s+32px\s+56px;\s+\}/,
  );
  assert.match(
    globalsCss,
    /@media\s+\(min-width:\s+640px\)\s+\{[\s\S]*?\.document-page\s+h1\s+\{\s+font-size:\s+32px;\s+\}/,
  );
  for (const file of ["src/components/legal-document.tsx"]) {
    const source = read(file);
    assert.match(
      source,
      /className="button\s+quiet"\s+href="\/"/,
      `${file}에 돌아가기 버튼이 없다`,
    );
    for (const page of ["privacy", "terms"])
      assert.match(
        read(`src/app/${page}/page.tsx`),
        /publicPageMetadata/,
        `${page}에 메타데이터가 없다`,
      );
    assert.match(source, /rel="noreferrer"/, `${file}에 외부 링크 rel이 없다`);
  }
});

test("협업 화면은 공용 머리말·대화 로딩·안전 신고를 재사용한다", () => {
  assert.match(read("src/components/collab-room.tsx"), /EmptyState/);
  assert.match(read("src/components/collab-room.tsx"), /ChatRoomLoading/);
  assert.match(read("src/components/collaboration-workspace.tsx"), /SectionHeader/);
  assert.match(read("src/components/safety-report.tsx"), /ReportButton/);
});

test("협업·안전 계약(API·역할·캡처 제외)을 유지한다", () => {
  const room = read("src/components/collab-room.tsx");
  assert.match(room, /endpoint\s+\+\s+"progress\//);
  assert.match(room, /endpoint\s+\+\s+"messages\//);
  assert.match(room, /ph-no-capture/);
  assert.match(room, /role="alert"/);
  assert.match(read("src/components/chat-message.tsx"), /role="separator"/);
  assert.match(read("src/components/chat-composer.tsx"), /label\s+=\s+"메시지\s+입력"/);
  const workspace = read("src/components/collaboration-workspace.tsx");
  assert.match(workspace, /SECTION_PAGE_SIZE\s+=\s+20/);
  assert.match(workspace, /aria-expanded=\{contextOpen\}/);
  assert.match(workspace, /ph-no-capture/);
  const safety = read("src/components/safety-report.tsx");
  assert.match(safety, /reports\//);
  assert.doesNotMatch(safety, /blocks\//);
  assert.match(safety, /validateReportInput/);
  assert.match(safety, /"alert"/);
});

test("진입·연결·분석 동기화는 시각 요소 없이 계약을 유지한다", () => {
  const home = read("src/app/page.tsx");
  assert.match(home, /PostHogSync\s+analyticsId=\{null\}\s+surface="main"\s+role=\{null\}/);
  assert.match(home, /SURFACE_URLS\.influencer/);
  assert.match(home, /SURFACE_URLS\.advertiser/);
  const connect = read("src/app/connect/page.tsx");
  assert.match(
    read("src/products/creator/session.ts"),
    /currentSurface\(\)\)?\s+!==\s+"influencer"/,
  );
  assert.match(connect, /CreatorWorkspace[^>]*\s+connecting/);
  const sync = read("src/components/posthog-sync.tsx");
  assert.match(sync, /return\s+null;/);
  assert.match(sync, /withAnalytics/);
  assert.match(sync, /withAnalytics/);
  const tab = read("src/components/use-url-tab.ts");
  assert.match(tab, /export\s+function\s+useUrlTab/);
  assert.doesNotMatch(tab, /export\s+function\s+useDetailUrl/);
  assert.match(tab, /THREAD_EVENT/);
  assert.doesNotMatch(tab, /className|return\s+</);
});

test("에러 화면은 텍스트와 버튼을 가운데로 둔다", () => {
  assert.match(globalsCss, /\.error-page\s+\{[^}]*text-align:\s+center;/);
  for (const file of ["src/app/error.tsx", "src/app/global-error.tsx", "src/app/not-found.tsx"]) {
    assert.match(read(file), /className="empty-actions"/, `${file}에 가운데 버튼 행이 없다`);
  }
});

test("채팅 메인은 패널과 분리되어 한 열만 사용한다", () => {
  assert.match(globalsCss, /\.collaboration-workspace\s+\{[^}]*flex-direction:\s+column;/);
  assert.doesNotMatch(globalsCss, /workspace-no-conversations|mobile-detail/);
});
