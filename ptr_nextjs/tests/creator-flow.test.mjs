import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const read = (file) => readFileSync(join(root, file), "utf8");

const globalsCss = read("src/app/globals.css");

test("인플루언서 대시보드는 모바일 우선으로 쌓인다", () => {
  assert.match(globalsCss, /\.channel-summary\s+\{[^}]*flex-direction:\s+column;/);
  assert.match(
    globalsCss,
    /\.dashboard-controls\s+\{\s+display:\s+flex;\s+flex-direction:\s+column;/,
  );
  assert.match(globalsCss, /\.sync-line\s+\{\s+display:\s+flex;\s+flex-direction:\s+column;/);
  assert.match(
    globalsCss,
    /\.metric-grid\s+\{\s+display:\s+grid;\s+grid-template-columns:\s+repeat\(2,\s+1fr\);/,
  );
  assert.match(
    globalsCss,
    /\.secondary-metrics\s+\{\s+display:\s+grid;\s+grid-template-columns:\s+repeat\(2,\s+minmax\(0,\s+1fr\)\);/,
  );
  assert.match(globalsCss, /\.report-grid\s+\{\s+display:\s+grid;\s+grid-template-columns:\s+1fr;/);
  assert.match(
    globalsCss,
    /\.channel-navigation\s+\{\s+display:\s+flex;\s+flex-direction:\s+column;/,
  );
  assert.match(
    globalsCss,
    /@media\s+\(min-width:\s+800px\)\s+\{[\s\S]*?\.metric-grid\s+\{\s+grid-template-columns:\s+repeat\(4,\s+1fr\);/,
  );
  assert.match(
    globalsCss,
    /@media\s+\(min-width:\s+1150px\)\s+\{[\s\S]*?\.report-grid\s+\{\s+grid-template-columns:\s+repeat\(3,\s+minmax\(0,\s+1fr\)\);/,
  );
  assert.match(
    globalsCss,
    /\.channel-manage-row\s+\{\s+display:\s+flex;\s+flex-direction:\s+column;/,
  );
});

test("인플루언서 탐색·매칭 카드는 좁은 화면에서 한 열로 둔다", () => {
  assert.match(globalsCss, /\.market-keyword-search\s+\{[^}]*flex:\s+1\s+1\s+100%;/);
  assert.match(
    globalsCss,
    /\.creator-market\s+\.market-back\s+\{\s+display:\s+inline-flex;\s+width:\s+100%;/,
  );
  assert.match(globalsCss, /\.matching-card\s+\{[^}]*padding:\s+24px\s+0;/);
  assert.match(globalsCss, /\.card-heading\s+\{[^}]*flex-wrap:\s+wrap;/);
  assert.match(
    globalsCss,
    /@media\s+\(min-width:\s+641px\)\s+\{[\s\S]*?\.matching-card\s+\{\s+padding:\s+28px\s+0;/,
  );
  assert.match(globalsCss, /\.channel-confirm\s+>\s+\.button\s+\{\s+width:\s+100%;/);
});

test("인플루언서 선택자는 하드코딩 색 대신 토큰을 쓴다", () => {
  assert.match(globalsCss, /\.metric\s+\{[^}]*border-top:\s+1px\s+solid\s+var\(--line\);/);
  assert.match(globalsCss, /\.report-note\s+strong\s+\{\s+color:\s+var\(--warn\);/);
  assert.match(globalsCss, /td\s+a\s+\{\s+text-decoration-color:\s+var\(--line-strong\);/);
  assert.match(
    globalsCss,
    /\.market-filters\s+\.filter-keyword\s+input\s+\{[^}]*border:\s+1px\s+solid\s+var\(--line-strong\);/,
  );
  assert.doesNotMatch(globalsCss, /\.metric\s+\{[^}]*#ecefe7/);
  assert.doesNotMatch(globalsCss, /\.report-note\s+strong\s+\{[^}]*#90621c/);
});

test("인플루언서 화면은 공용 머리말·빈 상태를 재사용한다", () => {
  for (const file of [
    "src/components/creator-app.tsx",
    "src/components/creator-matching.tsx",
    "src/components/creator-channel-list.tsx",
    "src/components/company-list.tsx",
  ]) {
    const source = read(file);
    assert.match(source, /EmptyState/, `${file}에 EmptyState가 없다`);
  }
  for (const file of [
    "src/components/creator-reports.tsx",
    "src/components/creator-matching.tsx",
  ]) {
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
  assert.doesNotMatch(matching, /탐색에서\s+숨기기|협업\s+조건\s+삭제·미확정\s+공유\s+철회/);
  assert.doesNotMatch(matching, /이\s+채널로\s+브랜드\s+매칭에\s+참여/);
  assert.doesNotMatch(matching, /role="switch"/);
  assert.doesNotMatch(
    read("src/components/matching-shared.tsx"),
    /revoke_share|협업\s+참여\s+중단|다시\s+공유하면/,
  );
});
