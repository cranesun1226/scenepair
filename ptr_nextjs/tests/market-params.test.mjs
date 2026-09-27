import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import {
  DISCOVER_PARAM_KEYS,
  currentMarketParams,
  parseAmountParam,
  parseCompanyRegistrationParam,
  parseFlagParam,
  parseKeywordParam,
  parseOrderingParam,
  parsePageParam,
  parsePplParams,
  parseRangeParams,
  readMarketParams,
  serializeMarketParams,
  writeMarketParams,
} from "../src/lib/market-params.ts";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const ORDERINGS = ["recent", "budget_desc"];

test("기업 가입 여부는 허용 값만 읽고 기본값은 전체다", () => {
  assert.equal(parseCompanyRegistrationParam("registered"), "registered");
  assert.equal(parseCompanyRegistrationParam("external"), "external");
  assert.equal(parseCompanyRegistrationParam("all"), "all");
  assert.equal(parseCompanyRegistrationParam("unknown"), "all");
  assert.equal(parseCompanyRegistrationParam(null), "all");
});

test("검색어·금액·정렬·플래그·페이지를 검증하고 기본값으로 되돌린다", () => {
  assert.equal(parseKeywordParam("  브랜드 "), "브랜드");
  assert.equal(parseKeywordParam("x".repeat(200)).length, 120);
  assert.equal(parseAmountParam("007"), "7");
  assert.equal(parseAmountParam("1,000"), "");
  assert.equal(parseAmountParam("-5"), "");
  assert.deepEqual(parseRangeParams("300", "100"), { min: "300", max: "" });
  assert.deepEqual(parseRangeParams("", "100"), { min: "", max: "100" });
  assert.equal(parseOrderingParam("budget_desc", ORDERINGS, "recent"), "budget_desc");
  assert.equal(parseOrderingParam("price", ORDERINGS, "recent"), "recent");
  assert.equal(parseFlagParam("1"), true);
  assert.equal(parseFlagParam("TRUE"), true);
  assert.equal(parseFlagParam("yes"), false);
  assert.equal(parseFlagParam(null), false);
  assert.equal(parsePageParam("3"), 3);
  assert.equal(parsePageParam("0"), 1);
  assert.equal(parsePageParam("abc"), 1);
  assert.equal(parsePageParam(null), 1);
});

test("PPL 선택은 허용 코드만 순서대로 중복 없이 둔다", () => {
  assert.deepEqual(parsePplParams(["SHORTS", "NOPE", "SHORTS", "BRANDED"], ["BRANDED", "SHORTS"]), ["SHORTS", "BRANDED"]);
  assert.deepEqual(parsePplParams([], ["BRANDED"]), []);
});

test("URL에서 탐색 상태를 읽는다", () => {
  const state = readMarketParams(new URLSearchParams("q=브랜드&ppl=SHORTS&ppl=NOPE&min=100&max=50&sort=budget_desc&hide=1&page=2&campaign=abc&tab=market"), ORDERINGS, "recent", ["BRANDED", "SHORTS"]);
  assert.deepEqual(state, {
    keyword: "브랜드",
    ppl: ["SHORTS"],
    min: "100",
    max: "",
    ordering: "budget_desc",
    hideContacted: true,
    page: 2,
    campaign: "abc",
  });
});

test("기본값은 생략하고 다른 파라미터는 유지한 채 쓴다", () => {
  const url = new URL("https://console.test/?tab=market&sort=zzz");
  writeMarketParams(url, { keyword: "", ppl: [], min: "", max: "", ordering: "recent", hideContacted: false, page: 1, campaign: "" }, "recent");
  assert.equal(url.search, "?tab=market");
  const full = new URL("https://console.test/?tab=market");
  writeMarketParams(full, { keyword: "브랜드", ppl: ["SHORTS"], min: "100", max: "", ordering: "budget_desc", hideContacted: true, page: 2, campaign: "abc" }, "recent");
  assert.equal(full.search, "?tab=market&q=%EB%B8%8C%EB%9E%9C%EB%93%9C&ppl=SHORTS&min=100&sort=budget_desc&hide=1&page=2&campaign=abc");
});

test("범위 밖 키는 쓰기·비교에서 제외한다", () => {
  const url = new URL("https://console.test/?tab=market&campaign=abc&page=2");
  writeMarketParams(url, { keyword: "", ppl: [], min: "", max: "", ordering: "recent", hideContacted: false, page: 1, campaign: "" }, "recent", DISCOVER_PARAM_KEYS);
  assert.equal(url.search, "?tab=market&campaign=abc");
  assert.equal(currentMarketParams(url.searchParams, DISCOVER_PARAM_KEYS), "");
});

test("양쪽 탐색은 공통 훅으로 필터·페이지와 브라우저 이력을 동기화한다", () => {
  for (const file of ["company-list.tsx", "creator-channel-list.tsx"]) {
    const source = readFileSync(join(root, "src/components", file), "utf8");
    assert.match(source, /useDiscoveryFilters/);
    assert.match(source, /discoveryParams/);
  }
  const shared = readFileSync(join(root, "src/components/discovery-shared.tsx"), "utf8");
  assert.match(shared, /readMarketParams/);
  assert.match(shared, /writeMarketParams/);
  assert.match(shared, /addEventListener\("popstate"/);
  assert.match(shared, /history\.pushState/);
  assert.match(shared, /history\.replaceState/);
  assert.match(shared, /limit: "20"/);
  assert.doesNotMatch(shared, /params\.set\("campaign_id"/);
});

test("페이지 제외 직렬화로 필터 단독 변경을 판별한다", () => {
  const base = { keyword: "", ppl: [], min: "", max: "", ordering: "recent", hideContacted: false, page: 1, campaign: "" };
  assert.equal(serializeMarketParams({ ...base, page: 3 }, "recent", false), serializeMarketParams(base, "recent", false));
  assert.notEqual(serializeMarketParams({ ...base, page: 3 }, "recent"), serializeMarketParams(base, "recent"));
  assert.equal(currentMarketParams(new URLSearchParams("tab=market&page=3&page=3")), "page=3&page=3");
});
