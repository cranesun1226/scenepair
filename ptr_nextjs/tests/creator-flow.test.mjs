import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const read = file => readFileSync(join(root, file), "utf8");

const globalsCss = read("src/app/globals.css");

test("인플루언서 대시보드는 모바일 우선으로 쌓인다", () => {
  assert.match(globalsCss, /\.channel-summary \{[^}]*flex-direction: column;/);
  assert.match(globalsCss, /\.dashboard-controls \{ display: flex; flex-direction: column;/);
  assert.match(globalsCss, /\.sync-line \{ display: flex; flex-direction: column;/);
  assert.match(globalsCss, /\.metric-grid \{ display: grid; grid-template-columns: repeat\(2, 1fr\);/);
  assert.match(globalsCss, /\.secondary-metrics \{ display: grid; grid-template-columns: repeat\(2, minmax\(0, 1fr\)\);/);
  assert.match(globalsCss, /\.report-grid \{ display: grid; grid-template-columns: 1fr;/);
  assert.match(globalsCss, /\.channel-navigation \{ display: flex; flex-direction: column;/);
  assert.match(globalsCss, /@media \(min-width: 800px\) \{[\s\S]*?\.metric-grid \{ grid-template-columns: repeat\(4, 1fr\);/);
  assert.match(globalsCss, /@media \(min-width: 1150px\) \{[\s\S]*?\.report-grid \{ grid-template-columns: repeat\(3, minmax\(0, 1fr\)\);/);
  assert.match(globalsCss, /\.channel-manage-row \{ display: flex; flex-direction: column;/);
});

test("인플루언서 탐색·매칭 카드는 좁은 화면에서 한 열로 둔다", () => {
  assert.match(globalsCss, /\.market-keyword-search \{[^}]*flex: 1 1 100%;/);
  assert.match(globalsCss, /\.creator-market \.market-back \{ display: inline-flex; width: 100%;/);
  assert.match(globalsCss, /\.matching-card \{[^}]*padding: 24px 0;/);
  assert.match(globalsCss, /\.card-heading \{[^}]*flex-wrap: wrap;/);
  assert.match(globalsCss, /@media \(min-width: 641px\) \{[\s\S]*?\.matching-card \{ padding: 28px 0;/);
  assert.match(globalsCss, /\.channel-confirm > \.button \{ width: 100%;/);
});

test("인플루언서 선택자는 하드코딩 색 대신 토큰을 쓴다", () => {
  assert.match(globalsCss, /\.metric \{[^}]*border-top: 1px solid var\(--line\);/);
  assert.match(globalsCss, /\.report-note strong \{ color: var\(--warn\);/);
  assert.match(globalsCss, /td a \{ text-decoration-color: var\(--line-strong\);/);
  assert.match(globalsCss, /\.market-filters \.filter-keyword input \{[^}]*border: 1px solid var\(--line-strong\);/);
  assert.doesNotMatch(globalsCss, /\.metric \{[^}]*#ecefe7/);
  assert.doesNotMatch(globalsCss, /\.report-note strong \{[^}]*#90621c/);
});

test("인플루언서 화면은 공용 머리말·빈 상태를 재사용한다", () => {
  for (const file of ["src/components/creator-app.tsx", "src/components/creator-matching.tsx", "src/components/creator-channel-list.tsx", "src/components/company-list.tsx"]) {
    const source = read(file);
    assert.match(source, /EmptyState/, `${file}에 EmptyState가 없다`);
  }
  for (const file of ["src/components/creator-reports.tsx", "src/components/creator-matching.tsx"]) {
    const source = read(file);
    assert.match(source, /SectionHeader/, `${file}에 SectionHeader가 없다`);
  }
  assert.match(read("src/components/creator-reports.tsx"), /className="report-section"/);
  const matching = read("src/components/creator-matching.tsx");
  assert.match(matching, /matching\/channels\/.*\/profile\/save\//);
  assert.match(matching, /PplPriceRows/);
  assert.doesNotMatch(matching, /profile\/visibility\//);
  assert.doesNotMatch(matching, /profile\/clear-impact\//);
  assert.doesNotMatch(matching, /profile\/clear\//);
  assert.doesNotMatch(matching, /탐색에서 숨기기|협업 조건 삭제·미확정 공유 철회/);
  assert.doesNotMatch(matching, /이 채널로 브랜드 매칭에 참여/);
  assert.doesNotMatch(matching, /role="switch"/);
  assert.doesNotMatch(read("src/components/matching-shared.tsx"), /revoke_share|협업 참여 중단|다시 공유하면/);
});

test("탐색은 목록에서 외부 링크와 문의 채팅을 바로 연다", () => {
  for (const file of ["src/components/company-list.tsx", "src/components/creator-channel-list.tsx"]) {
    const source = read(file);
    assert.match(source, /DiscoveryRow/);
    assert.match(source, /DiscoveryIdentity/);
    assert.match(source, /openDiscoveryChat/);
    assert.match(source, /aria-expanded=\{open\}/);
    assert.match(source, /role="alert"/);
    assert.doesNotMatch(source, /market-detail|<Modal title=/);
  }
  assert.match(read("src/components/discovery-shared.tsx"), /data-market-key=\{itemKey\}/);
  assert.match(read("src/components/discovery-shared.tsx"), /target="_blank" rel="noopener noreferrer"/);
  assert.match(read("src/components/company-list.tsx"), /matching\/discover\//);
  assert.match(read("src/components/company-list.tsx"), /matching\/company-directory\//);
  assert.match(read("src/components/creator-channel-list.tsx"), /business\/creators\//);
  assert.match(read("src/components/inquiry-chat.tsx"), /inquiries\/start\//);
  assert.match(read("src/components/inquiry-chat.tsx"), /prepareMessage/);
  assert.match(read("src/components/creator-app.tsx"), /PostHogSync/);
});
