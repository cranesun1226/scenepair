import assert from "node:assert/strict";
import test from "node:test";
import {
  CONSOLE_DEFAULT_TAB,
  CONSOLE_HIDDEN_TABS,
  CONSOLE_NAV,
  TAB_SELECTION_PARAMS,
  consoleAllowedKeys,
  consoleTabKeys,
  consoleTabMeta,
  isConsoleTab,
  pruneSelectionsForTab,
} from "../src/lib/console-nav.ts";

test("인플루언서는 홈, 광고주는 채팅에서 시작한다", () => {
  assert.deepEqual(CONSOLE_DEFAULT_TAB, { creator: "home", business: "workspace" });
  assert.ok(consoleTabKeys("creator").includes(CONSOLE_DEFAULT_TAB.creator));
  assert.ok(consoleTabKeys("business").includes(CONSOLE_DEFAULT_TAB.business));
});

test("기존 서비스 탭이 사이드바에 빠짐없이 담긴다", () => {
  assert.deepEqual(consoleTabKeys("creator"), [
    "home",
    "market",
    "workspace",
    "review",
    "channel",
    "settings",
  ]);
  assert.deepEqual(consoleTabKeys("business"), [
    "workspace",
    "creators",
    "review",
    "company",
    "credits",
    "settings",
  ]);
});

test("섹션 안에서 탭 키가 중복되지 않는다", () => {
  for (const role of ["creator", "business"]) {
    const keys = CONSOLE_NAV[role].flatMap((section) => section.items.map((item) => item.key));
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
  assert.equal(consoleTabMeta("business", "company")?.label, "광고주 정보");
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
  assert.deepEqual(
    CONSOLE_NAV["creator"].map((section) => section.items.length),
    [5, 1],
  );
  assert.deepEqual(
    CONSOLE_NAV["business"].map((section) => section.items.length),
    [5, 1],
  );
});

test("모든 탭의 선택 소유권이 등록되어 있다", () => {
  for (const role of ["creator", "business"]) {
    for (const key of consoleAllowedKeys(role)) {
      assert.ok(Array.isArray(TAB_SELECTION_PARAMS[role][key]), `${role}/${key} 소유권 누락`);
    }
  }
});

test("탭 전환 정리는 대상 탭 소유 선택만 남긴다", () => {
  const url = new URL(
    "https://console.test/?tab=workspace&thread=offer:1&chatView=list&request=2&opportunity=company:3&advertiser=company-uuid&creator=4:BRANDED&channelTab=videos",
  );
  assert.equal(pruneSelectionsForTab(url, "creator", "market"), true);
  assert.equal(
    url.search,
    "?tab=workspace&opportunity=company%3A3&advertiser=company-uuid&channelTab=videos",
  );
  assert.equal(pruneSelectionsForTab(url, "creator", "market"), false);
  assert.equal(pruneSelectionsForTab(url, "creator", "workspace"), true);
  assert.equal(url.searchParams.has("advertiser"), false);
});

test("채팅 탭은 스레드만 유지하고 예전 보기·의뢰 선택은 지운다", () => {
  const url = new URL("https://console.test/?tab=company&thread=offer:1&chatView=list&request=2");
  assert.equal(pruneSelectionsForTab(url, "business", "workspace"), true);
  assert.equal(url.search, "?tab=company&thread=offer%3A1");
});

test("레거시 의뢰 탭도 의뢰 선택을 소유한다", () => {
  const url = new URL("https://console.test/?request=2&creator=4:BRANDED");
  assert.equal(pruneSelectionsForTab(url, "business", "requests"), true);
  assert.equal(url.search, "?request=2");
});
