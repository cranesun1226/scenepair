import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const read = file => readFileSync(join(root, file), "utf8");

const globalsCss = read("src/app/globals.css");
const consoleCss = read("src/app/console.css");
const tokensCss = read("src/app/tokens.css");

test("협업 공간·대화방은 모바일 우선으로 쌓인다", () => {
  assert.match(globalsCss, /\.collaboration-workspace \{ position: relative; display: block;/);
  assert.match(globalsCss, /@media \(min-width: 701px\) \{[\s\S]*?\.collaboration-workspace \{ display: grid;/);
  assert.match(globalsCss, /\.workspace-main \{ display: none; \}/);
  assert.match(globalsCss, /\.workspace-mobile-back \{ display: block;/);
  assert.match(globalsCss, /\.room-composer \{ display: flex; flex-direction: column;/);
  assert.match(globalsCss, /@media \(min-width: 641px\) \{[\s\S]*?\.room-composer \{ flex-direction: row;/);
  assert.match(globalsCss, /\.comment-row \{ display: grid; grid-template-columns: 1fr 1fr;/);
  assert.match(globalsCss, /\.stepper li \{ flex: 0 0 auto;/);
  assert.match(globalsCss, /\.room-bubble \{[^}]*max-width: 92%;/);
  assert.match(globalsCss, /@media \(min-width: 641px\) \{[\s\S]*?\.room-bubble \{ max-width: 78%;/);
});

test("협업 선택자는 하드코딩 색 대신 토큰을 쓴다", () => {
  for (const token of ["--brand-line", "--surface-veil"]) {
    assert.ok(tokensCss.includes(token), `${token} 토큰이 없다`);
  }
  assert.match(globalsCss, /\.room-bubble\.mine \{[^}]*border-color: var\(--brand-line\);/);
  assert.match(globalsCss, /\.room-composer textarea \{[^}]*border: 1px solid var\(--line-strong\);/);
  assert.match(globalsCss, /\.workspace-next-action \{[^}]*background: var\(--green-soft\);/);
  assert.match(globalsCss, /\.schedule-proposal \{[^}]*border: 1px solid var\(--brand-line\);/);
  assert.match(globalsCss, /\.consultation-intro \{[^}]*background: var\(--surface\);/);
  assert.match(globalsCss, /\.room-messages \.empty-state \{/);
  assert.doesNotMatch(globalsCss, /📎/);
  assert.doesNotMatch(globalsCss, /\.room-card \{[^}]*border-left-width/);
});

test("콘솔 셸은 모바일 우선으로 쌓이고 토큰을 쓴다", () => {
  assert.match(consoleCss, /\.console \{[^}]*grid-template-columns: minmax\(0, 1fr\);/);
  assert.match(consoleCss, /@media \(min-width: 921px\) \{[\s\S]*?\.console \{[\s\S]*?grid-template-columns: 248px minmax\(0, 1fr\);/);
  assert.match(consoleCss, /\.console-sidebar \{[^}]*position: fixed;/);
  assert.match(consoleCss, /\.console-menu-button \{[^}]*display: inline-flex;/);
  assert.match(consoleCss, /\.console-mininav \{[^}]*background: var\(--surface-veil\);/);
  assert.match(consoleCss, /\.console-scrim \{[^}]*background: var\(--overlay\);/);
  assert.match(consoleCss, /\.console-nav-item:hover \{[^}]*background: var\(--neutral-soft\);/);
  assert.match(consoleCss, /\.stat-grid \{[^}]*grid-template-columns: minmax\(0, 1fr\) minmax\(0, 1fr\);/);
  assert.match(consoleCss, /\.hero-steps \{[^}]*grid-template-columns: minmax\(0, 1fr\);/);
  assert.match(consoleCss, /@media \(min-width: 1081px\) \{[\s\S]*?\.stat-grid \{[\s\S]*?grid-template-columns: repeat\(4, minmax\(0, 1fr\)\);/);
  assert.doesNotMatch(consoleCss, /@media \(max-width/);
  assert.doesNotMatch(consoleCss, /#[0-9a-fA-F]{3,8}\b/);
});

test("문서 페이지는 모바일 우선 타이포그래피를 쓴다", () => {
  assert.match(globalsCss, /\.document-page \{ max-width: 760px; padding-block: 32px 56px; \}/);
  assert.match(globalsCss, /@media \(min-width: 640px\) \{[\s\S]*?\.document-page h1 \{ font-size: 32px; \}/);
  for (const file of ["src/app/privacy/page.tsx", "src/app/terms/page.tsx"]) {
    const source = read(file);
    assert.match(source, /className="button quiet" href="\/"/, `${file}에 돌아가기 버튼이 없다`);
    assert.match(source, /generateMetadata/, `${file}에 메타데이터가 없다`);
    assert.match(source, /rel="noreferrer"/, `${file}에 외부 링크 rel이 없다`);
  }
});

test("협업 화면은 공용 머리말·빈 상태·로딩을 재사용한다", () => {
  assert.match(read("src/components/collab-room.tsx"), /EmptyState/);
  assert.match(read("src/components/collab-room.tsx"), /LoadingBlock/);
  assert.match(read("src/components/collaboration-workspace.tsx"), /EmptyState/);
  assert.match(read("src/components/collaboration-workspace.tsx"), /SectionHeader/);
  assert.match(read("src/components/safety-report.tsx"), /EmptyState/);
  assert.match(read("src/components/safety-report.tsx"), /SectionHeader/);
});

test("협업·안전 계약(API·역할·캡처 제외)을 유지한다", () => {
  const room = read("src/components/collab-room.tsx");
  assert.match(room, /room\/progress\//);
  assert.match(room, /room\/messages\//);
  assert.match(room, /ph-no-capture/);
  assert.match(room, /role="alert"/);
  assert.match(room, /role="separator"/);
  assert.match(room, /aria-label="메시지 입력"/);
  const workspace = read("src/components/collaboration-workspace.tsx");
  assert.match(workspace, /SECTION_PAGE_SIZE = 30/);
  assert.match(workspace, /aria-hidden=\{!contextOpen\}/);
  assert.match(workspace, /inert=\{!contextOpen\}/);
  assert.match(workspace, /aria-label="현황 닫기"/);
  assert.match(workspace, /aria-expanded=\{contextOpen\}/);
  assert.match(workspace, /ph-no-capture/);
  const safety = read("src/components/safety-report.tsx");
  assert.match(safety, /reports\//);
  assert.match(safety, /blocks\//);
  assert.match(safety, /validateReportInput/);
  assert.match(safety, /role="alert"/);
});

test("진입·연결·분석 동기화는 시각 요소 없이 계약을 유지한다", () => {
  const home = read("src/app/page.tsx");
  assert.match(home, /PostHogSync analyticsId=\{null\} surface="main" role=\{null\}/);
  assert.match(home, /SURFACE_URLS\.influencer/);
  assert.match(home, /SURFACE_URLS\.advertiser/);
  const connect = read("src/app/connect/page.tsx");
  assert.match(connect, /currentSurface\(\) !== "influencer"/);
  assert.match(connect, /CreatorApp connecting/);
  const sync = read("src/components/posthog-sync.tsx");
  assert.match(sync, /return null;/);
  assert.match(sync, /posthog\.identify/);
  assert.match(sync, /opt_in_capturing/);
  const tab = read("src/components/use-url-tab.ts");
  assert.match(tab, /export function useUrlTab/);
  assert.match(tab, /export function useDetailUrl/);
  assert.match(tab, /THREAD_EVENT/);
  assert.doesNotMatch(tab, /className|return </);
});

test("에러 화면은 텍스트와 버튼을 가운데로 둔다", () => {
  assert.match(globalsCss, /\.error-page \{[^}]*text-align: center;/);
  for (const file of ["src/app/error.tsx", "src/app/global-error.tsx", "src/app/not-found.tsx"]) {
    assert.match(read(file), /className="empty-actions"/, `${file}에 가운데 버튼 행이 없다`);
  }
});

test("대화 없는 협업 공간은 빈 목록을 숨기고 한 열로 둔다", () => {
  assert.match(globalsCss, /\.collaboration-workspace\.workspace-no-conversations \.workspace-list \{ display: none; \}/);
  assert.match(globalsCss, /@media \(min-width: 701px\) \{[\s\S]*?\.collaboration-workspace\.workspace-no-conversations \{ grid-template-columns: minmax\(0, 1fr\); \}/);
  assert.doesNotMatch(globalsCss, /\.workspace-no-conversations \.workspace-list \{ display: flex; \}/);
});

test("의뢰가 없을 때 머리말 설명을 빈 상태와 중복하지 않는다", () => {
  assert.match(read("src/components/business-requests.tsx"), /\{campaigns\.length \? <p className="small-muted">의뢰를 접수하면/);
});
