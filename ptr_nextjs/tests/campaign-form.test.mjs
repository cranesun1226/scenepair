import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { stripTypeScriptTypes } from "node:module";
import test from "node:test";
import { ApiError } from "../src/lib/creator-api.ts";
// Match the app's extensionless TS import without changing production compiler settings.
const source = readFileSync(new URL("../src/lib/campaign-form.ts", import.meta.url), "utf8").replace('from "./matching-options"', `from "${new URL("../src/lib/matching-options.ts", import.meta.url).href}"`);
const { emptyDraft, validateCampaignDraft, draftPayload, toDraft } = await import(`data:text/javascript;base64,${Buffer.from(stripTypeScriptTypes(source)).toString("base64")}`);
const valid = { ...emptyDraft, brand: "브랜드", objective: "브랜드·제품 인지도", desiredPplType: "PLANNED", budgetMin: "1", budgetMax: "1000000", deliverables: "영상 1개" };

test("의뢰는 명시적 협의 일정으로 시작하고 초안과 공개 검증을 구분한다", () => {
  assert.equal(emptyDraft.scheduleType, "FLEXIBLE");
  assert.deepEqual(validateCampaignDraft(emptyDraft, false), {});
  assert.ok(validateCampaignDraft(emptyDraft, true).brand);
  assert.deepEqual(validateCampaignDraft(valid, true), {});
  assert.equal(draftPayload(emptyDraft).budget_min, 0);
});
test("잘못된 금액을 0으로 바꾸지 않고 필드별로 거절한다", () => {
  for (const value of ["-1", "1.5", "1e5", "NaN", "9007199254740992"]) {
    assert.ok(validateCampaignDraft({ ...valid, budgetMin: value }, false).budget_min, value);
    assert.ok(validateCampaignDraft({ ...valid, budgetMin: value }, true).budget_min, value);
  }
  assert.ok(validateCampaignDraft({ ...valid, budgetMin: "0" }, true).budget_min);
  assert.ok(validateCampaignDraft({ ...valid, budgetMax: "0" }, true).budget_max);
  assert.ok(validateCampaignDraft({ ...valid, budgetMin: "2000000" }, true).budget_max);
  assert.deepEqual(validateCampaignDraft({ ...valid, budgetMax: String(Number.MAX_SAFE_INTEGER) }, true), {});
});
test("날짜·URL·긴 산출물은 공개 전에 해당 필드에서 검증한다", () => {
  assert.ok(validateCampaignDraft({ ...valid, productUrl: "javascript:alert(1)" }, true).product_url);
  assert.ok(validateCampaignDraft({ ...valid, scheduleType: "RANGE", scheduleFrom: "2026-10-10", scheduleUntil: "2026-10-01" }, true).schedule);
  assert.ok(validateCampaignDraft({ ...valid, scheduleType: "DATE", scheduleDate: "2026-02-30" }, true).schedule);
  assert.ok(validateCampaignDraft({ ...valid, deliverables: "가".repeat(5001) }, false).deliverables);
  assert.deepEqual(validateCampaignDraft({ ...valid, scheduleType: "DATE", scheduleDate: "2026-10-10" }, true), {});
});
test("기존 초안의 조건과 수정 횟수를 다시 불러온다", () => {
  const restored = toDraft({ ...draftPayload(valid), revisions: 8 });
  assert.equal(restored.revisions, 8);
  assert.equal(restored.budgetMin, "1");
  assert.equal(restored.scheduleType, "FLEXIBLE");
});
test("API 필드 오류는 문자열 목록만 보존하며 기존 메시지와 호환된다", () => {
  const error = new ApiError("VALIDATION_ERROR", "입력을 확인해 주세요", { budget_min: ["양수를 입력하세요"], unsafe: { data: "x" }, malformed: [1] });
  assert.equal(error.message, "입력을 확인해 주세요");
  assert.deepEqual(error.fieldErrors, { budget_min: ["양수를 입력하세요"] });
  assert.deepEqual(new ApiError("OTHER").fieldErrors, {});
});
