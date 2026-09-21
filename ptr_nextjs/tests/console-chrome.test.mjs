import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const globalsCss = readFileSync(new URL("../src/app/globals.css", import.meta.url), "utf8");
const consoleCss = readFileSync(new URL("../src/app/console.css", import.meta.url), "utf8");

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

test("목록·상세 전환 화면이 공용 스크롤 여백을 공유한다", () => {
  for (const file of ["discover-feed.tsx", "creator-discovery.tsx", "business-requests.tsx"]) {
    const source = readFileSync(new URL(`../src/components/${file}`, import.meta.url), "utf8");
    assert.ok(source.includes("creator-market"), `${file}이 공용 섹션 클래스를 쓰지 않는다`);
    assert.ok(source.includes("createSkipFirstRun"), `${file}이 마운트 스크롤 가드를 쓰지 않는다`);
  }
});
