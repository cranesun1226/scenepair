import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const read = file => readFileSync(join(root, file), "utf8");

const globalsCss = read("src/app/globals.css");
const tokensCss = read("src/app/tokens.css");

test("공용 토큰이 진입·게이트·소셜 버튼 색을 제공한다", () => {
  for (const token of ["--surface", "--action", "--brand", "--kakao", "--kakao-deep", "--youtube", "--youtube-deep", "--overlay"]) {
    assert.ok(tokensCss.includes(token), `${token} 토큰이 없다`);
  }
  assert.match(globalsCss, /\.entry-option--influencer \{ background: var\(--surface\); \}/);
  assert.match(globalsCss, /\.entry-option--advertiser \{ background: var\(--surface\); \}/);
  assert.match(globalsCss, /\.role-entry-panel \{[^}]*background: var\(--surface\);/);
  assert.match(globalsCss, /\.kakao-button \{[^}]*background: var\(--kakao\);/);
  assert.match(globalsCss, /\.youtube-button \{[^}]*background: var\(--youtube\);/);
  assert.match(globalsCss, /\.dialog-overlay \{[^}]*background: var\(--overlay\);/);
});

test("진입·게이트·공용 폼은 모바일 우선으로 쌓인다", () => {
  assert.match(globalsCss, /\.entry-options \{ display: grid; grid-template-columns: 1fr;/);
  assert.match(globalsCss, /\.role-entry \{[^}]*grid-template-columns: 1fr;/);
  assert.match(globalsCss, /\.form-grid \{ display: grid; grid-template-columns: 1fr;/);
  assert.match(globalsCss, /\.form-actions \{ display: flex; flex-direction: column;/);
  assert.match(globalsCss, /@media \(min-width: 640px\) \{[\s\S]*?\.form-grid \{ grid-template-columns: 1fr 1fr;/);
  assert.match(globalsCss, /\.section-header \{/);
  assert.match(globalsCss, /\.gate-account \{ margin-top: 20px; \}/);
});

test("원시 컴포넌트는 기존 계약을 유지하며 머리말·빈 상태를 제공한다", () => {
  const ui = read("src/components/ui.tsx");
  assert.match(ui, /export function SectionHeader\(/);
  assert.match(ui, /export function EmptyState\(/);
  assert.match(ui, /className="section-header"/);
  assert.match(ui, /empty-state\$\{compact/);
  assert.match(ui, /empty-state--compact/);
  assert.match(ui, /className="empty-actions"/);
  assert.match(ui, /role="dialog"/);
  assert.match(ui, /role="status"/);
});

test("진입·게이트 섹션은 접근 가능한 이름을 가진다", () => {
  for (const file of ["src/components/role-entry.tsx", "src/components/creator-gate.tsx", "src/components/advertiser-gate.tsx"]) {
    const source = read(file);
    assert.match(source, /EnrollmentLayout/, `${file}에 공용 온보딩 레이아웃이 없다`);
  }
  assert.match(read("src/components/enrollment-layout.tsx"), /aria-labelledby=/);
  const gate = read("src/components/advertiser-gate.tsx");
  assert.match(gate, /applicationErrors/);
  assert.match(gate, /role="alert"/);
  assert.match(read("src/components/business-fields.tsx"), /autoComplete: "tel"/);
  const account = read("src/components/gate-account.tsx");
  assert.match(account, /account\/withdraw\//);
  assert.match(account, /confirm: true/);
  assert.match(account, /className="gate-account"/);
});

test("OAuth 시작 폼은 계약·이중 제출 방지·동의를 유지한다", () => {
  const kakao = read("src/components/kakao-login.tsx");
  assert.match(kakao, /\/auth\/kakao\/start\//);
  assert.match(kakao, /name="next"/);
  assert.match(kakao, /LegalNotice/);
  assert.match(kakao, /action-consent/);
  const youtube = read("src/components/youtube-connect.tsx");
  assert.match(youtube, /\/api\/auth\/youtube\/start\//);
  assert.match(youtube, /name="mode"/);
  assert.match(youtube, /name="channel_id"/);
  assert.match(youtube, /aria-describedby/);
  for (const source of [kakao, youtube]) {
    assert.match(source, /querySelector\("button\[type=submit\]"\)\?\.setAttribute\("disabled", ""\)/);
  }
});
