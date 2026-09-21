import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");

test("양쪽 탐색의 페이지 이동은 목록 상단으로 스크롤하고 건수에 포커스한다", () => {
  for (const file of ["src/components/discover-feed.tsx", "src/components/creator-discovery.tsx"]) {
    const source = readFileSync(join(root, file), "utf8");
    assert.match(source, /function goPage\(next: number\)/);
    assert.match(source, /sectionRef\.current\?\.scrollIntoView\(\{ block: "start" \}\)/);
    assert.match(source, /countRef\.current\?\.focus\(\{ preventScroll: true \}\)/);
    assert.match(source, /ref=\{countRef\} tabIndex=\{-1\}/);
  }
});
