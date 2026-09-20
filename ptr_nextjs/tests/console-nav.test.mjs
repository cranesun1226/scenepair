import assert from "node:assert/strict";
import test from "node:test";
import { CONSOLE_DEFAULT_TAB, CONSOLE_HIDDEN_TABS, CONSOLE_NAV, consoleAllowedKeys, consoleTabKeys, consoleTabMeta, isConsoleTab } from "../src/lib/console-nav.ts";

test("양 역할의 기본 탭은 탐색이다", () => {
  assert.deepEqual(CONSOLE_DEFAULT_TAB, { creator: "market", business: "creators" });
  assert.ok(consoleTabKeys("creator").includes(CONSOLE_DEFAULT_TAB.creator));
  assert.ok(consoleTabKeys("business").includes(CONSOLE_DEFAULT_TAB.business));
});

test("기존 서비스 탭이 사이드바에 빠짐없이 담긴다", () => {
  assert.deepEqual(consoleTabKeys("creator"), ["market", "workspace", "channel", "settings"]);
  assert.deepEqual(consoleTabKeys("business"), ["creators", "workspace", "company", "settings"]);
});

test("섹션 안에서 탭 키가 중복되지 않는다", () => {
  for (const role of ["creator", "business"]) {
    const keys = CONSOLE_NAV[role].flatMap(section => section.items.map(item => item.key));
    assert.equal(new Set(keys).size, keys.length);
    for (const section of CONSOLE_NAV[role]) {
      assert.ok(section.label.length > 0);
      assert.ok(section.items.length > 0);
    }
  }
});

test("탭 메타데이터 조회와 소속 판별이 동작한다", () => {
  assert.equal(consoleTabMeta("creator", "market")?.label, "탐색");
  assert.equal(consoleTabMeta("business", "creators")?.label, "탐색");
  assert.equal(consoleTabMeta("business", "requests"), undefined);
  assert.equal(consoleTabMeta("creator", "channel")?.label, "채널");
  assert.equal(consoleTabMeta("business", "company")?.label, "기업");
  assert.equal(consoleTabMeta("creator", "company"), undefined);
  assert.equal(isConsoleTab("business", "settings"), true);
  assert.equal(isConsoleTab("creator", "unknown"), false);
});

test("레거시 의뢰 키는 사이드바 없이 URL로만 허용된다", () => {
  assert.deepEqual(CONSOLE_HIDDEN_TABS, { creator: [], business: ["requests"] });
  assert.ok(!consoleTabKeys("business").includes("requests"));
  assert.ok(consoleAllowedKeys("business").includes("requests"));
  assert.deepEqual(consoleAllowedKeys("creator"), consoleTabKeys("creator"));
});

test("양 역할의 섹션은 메인·설정으로 나뉜다", () => {
  assert.deepEqual(CONSOLE_NAV["creator"].map(section => section.items.length), [3, 1]);
  assert.deepEqual(CONSOLE_NAV["business"].map(section => section.items.length), [3, 1]);
});

test("사이드바 라벨은 모두 두 글자로 통일된다", () => {
  for (const role of ["creator", "business"]) {
    for (const key of consoleTabKeys(role)) {
      assert.equal([...(consoleTabMeta(role, key)?.label ?? "")].length, 2);
    }
  }
});
