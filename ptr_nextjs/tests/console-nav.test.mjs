import assert from "node:assert/strict";
import test from "node:test";
import { CONSOLE_DEFAULT_TAB, CONSOLE_NAV, consoleTabKeys, consoleTabMeta, isConsoleTab } from "../src/lib/console-nav.ts";

test("양 역할의 기본 탭은 개요 대시보드이다", () => {
  assert.equal(CONSOLE_DEFAULT_TAB, "overview");
  assert.ok(consoleTabKeys("creator").includes("overview"));
  assert.ok(consoleTabKeys("business").includes("overview"));
});

test("기존 서비스 탭이 사이드바에 빠짐없이 담긴다", () => {
  assert.deepEqual(consoleTabKeys("creator"), ["overview", "workspace", "market", "channel", "settings"]);
  assert.deepEqual(consoleTabKeys("business"), ["overview", "workspace", "requests", "creators", "company", "settings"]);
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
  assert.equal(consoleTabMeta("creator", "market")?.label, "지원");
  assert.equal(consoleTabMeta("business", "creators")?.label, "섭외");
  assert.equal(consoleTabMeta("business", "requests")?.label, "의뢰");
  assert.equal(consoleTabMeta("creator", "channel")?.label, "채널");
  assert.equal(consoleTabMeta("business", "company")?.label, "기업");
  assert.equal(consoleTabMeta("creator", "company"), undefined);
  assert.equal(isConsoleTab("business", "settings"), true);
  assert.equal(isConsoleTab("creator", "unknown"), false);
});

test("양 역할의 섹션은 메인·관리로 나뉜다", () => {
  assert.deepEqual(CONSOLE_NAV["creator"].map(section => section.items.length), [3, 2]);
  assert.deepEqual(CONSOLE_NAV["business"].map(section => section.items.length), [4, 2]);
});

test("사이드바 라벨은 모두 두 글자로 통일된다", () => {
  for (const role of ["creator", "business"]) {
    for (const key of consoleTabKeys(role)) {
      assert.equal([...(consoleTabMeta(role, key)?.label ?? "")].length, 2);
    }
  }
});
