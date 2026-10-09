import assert from "node:assert/strict";
import test from "node:test";
import {
  MARKET_PARAM_KEYS,
  parseAmountParam,
  parseFlagParam,
  parseKeywordParam,
  parseOrderingParam,
  parsePageParam,
  parsePplParams,
  parseRangeParams,
  readMarketParams,
  writeMarketParams,
} from "../src/lib/market-params.ts";

const ORDERINGS = ["recent", "budget_desc"];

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
  assert.deepEqual(parsePplParams(["SHORTS", "NOPE", "SHORTS", "BRANDED"], ["BRANDED", "SHORTS"]), [
    "SHORTS",
    "BRANDED",
  ]);
  assert.deepEqual(parsePplParams([], ["BRANDED"]), []);
});

test("URL에서 탐색 상태를 읽는다", () => {
  const state = readMarketParams(
    new URLSearchParams(
      "q=브랜드&ppl=SHORTS&ppl=NOPE&min=100&max=50&sort=budget_desc&hide=1&page=2&campaign=abc&tab=market",
    ),
    ORDERINGS,
    "recent",
    ["BRANDED", "SHORTS"],
  );
  assert.deepEqual(state, {
    keyword: "브랜드",
    ppl: ["SHORTS"],
    min: "100",
    max: "",
    ordering: "budget_desc",
    hideContacted: true,
    page: 2,
  });
});

test("기본값은 생략하고 다른 파라미터는 유지한 채 쓴다", () => {
  const url = new URL("https://console.test/?tab=market&sort=zzz");
  writeMarketParams(
    url,
    { keyword: "", ppl: [], min: "", max: "", ordering: "recent", hideContacted: false, page: 1 },
    "recent",
  );
  assert.equal(url.search, "?tab=market");
  const full = new URL("https://console.test/?tab=market");
  writeMarketParams(
    full,
    {
      keyword: "브랜드",
      ppl: ["SHORTS"],
      min: "100",
      max: "",
      ordering: "budget_desc",
      hideContacted: true,
      page: 2,
    },
    "recent",
  );
  assert.equal(
    full.search,
    "?tab=market&q=%EB%B8%8C%EB%9E%9C%EB%93%9C&ppl=SHORTS&min=100&sort=budget_desc&hide=1&page=2",
  );
});

test("범위 밖 키는 쓰기·비교에서 제외한다", () => {
  const url = new URL("https://console.test/?tab=market&campaign=abc&page=2");
  writeMarketParams(
    url,
    { keyword: "", ppl: [], min: "", max: "", ordering: "recent", hideContacted: false, page: 1 },
    "recent",
    MARKET_PARAM_KEYS,
  );
  assert.equal(url.search, "?tab=market&campaign=abc");
});

test("광고주 탐색 정렬은 최근 PPL 확인순이 기본이고 다른 정렬만 주소에 남긴다", async () => {
  const { readAdvertiserParams, writeAdvertiserParams } =
    await import("../src/lib/advertiser-params.ts");
  assert.equal(readAdvertiserParams(new URLSearchParams("")).sort, "ppl");
  assert.equal(readAdvertiserParams(new URLSearchParams("sort=recent")).sort, "recent");
  assert.equal(readAdvertiserParams(new URLSearchParams("sort=budget")).sort, "ppl");
  const url = new URL("https://porturun.test/console/discover?sort=recent&page=3");
  writeAdvertiserParams(url, { keyword: "", hideContacted: false, page: 1, sort: "ppl" });
  assert.equal(url.search, "");
  writeAdvertiserParams(url, { keyword: "선크림", hideContacted: true, page: 2, sort: "recent" });
  assert.equal(url.searchParams.get("sort"), "recent");
  assert.equal(url.searchParams.get("q"), "선크림");
});

test("광고주 탐색은 같은 검색어로 PPL 영상 보기를 주소에 남긴다", async () => {
  const { readAdvertiserParams, writeAdvertiserParams } =
    await import("../src/lib/advertiser-params.ts");
  assert.equal(readAdvertiserParams(new URLSearchParams("show=videos&q=선크림")).videos, true);
  assert.equal(readAdvertiserParams(new URLSearchParams("show=other")).videos, false);
  const url = new URL("https://porturun.test/console/discover?show=videos");
  writeAdvertiserParams(url, { keyword: "선크림", hideContacted: false, page: 1, sort: "ppl" });
  assert.equal(url.searchParams.has("show"), false);
  writeAdvertiserParams(url, {
    keyword: "선크림",
    hideContacted: false,
    page: 1,
    sort: "ppl",
    videos: true,
  });
  assert.equal(url.searchParams.get("show"), "videos");
});
