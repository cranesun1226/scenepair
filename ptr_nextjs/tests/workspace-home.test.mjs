import assert from "node:assert/strict";
import test from "node:test";
import { businessNextAction, groupCreatorOffers } from "../src/lib/workspace-home.ts";

const now = Date.parse("2026-09-15T12:00:00Z");
const campaign = (status = "SOURCING", id = "request-1") => ({ id, status });
const offer = (status, overrides = {}) => ({ id: status, status, campaign: campaign(), expires_at: "2026-09-16T12:00:00Z", final_terms: "", terms_version: 1, business_approved_version: 0, ...overrides });

test("응답 가능한 제안과 진행 중 협업을 분리하고 종료·만료 기록을 보존한다", () => {
  const result = groupCreatorOffers([
    offer("APPLIED"), offer("SENT"), offer("COUNTER"), offer("INTERESTED"), offer("SELECTED"),
    offer("CONFIRMED", { campaign: campaign("AGREED") }),
    offer("SENT", { expires_at: "2026-09-15T12:00:00Z" }),
    offer("CONFIRMED", { campaign: campaign("COMPLETED") }),
    offer("SELECTED", { campaign: campaign("CLOSED") }), offer("DECLINED"),
  ], now);
  assert.deepEqual(result.proposals.map(o => o.status), ["APPLIED", "SENT", "COUNTER", "INTERESTED"]);
  assert.deepEqual(result.ongoing.map(o => o.status), ["SELECTED", "CONFIRMED"]);
  assert.equal(result.history.length, 4);
});

test("조건 확정된 요청과 날짜가 잘못된 제안은 응답 가능한 제안으로 표시하지 않는다", () => {
  const result = groupCreatorOffers([offer("INTERESTED", { campaign: campaign("AGREED") }), offer("SENT", { expires_at: "invalid" })], now);
  assert.equal(result.proposals.length, 0);
  assert.equal(result.history.length, 2);
});

test("초안과 보완 요청은 기존 요청을 이어서 작성하도록 안내한다", () => {
  assert.deepEqual(businessNextAction(campaign("DRAFT"), [], now), { tab: "requests", compose: true, label: "요청 이어쓰기" });
  assert.deepEqual(businessNextAction(campaign("NEEDS_INFO"), [], now), { tab: "requests", compose: true, label: "조건 보완하기" });
});

test("같은 요청의 최신 조건 승인과 후보 확인을 안내한다", () => {
  const c = campaign();
  assert.equal(businessNextAction(c, [offer("SELECTED", { final_terms: "조건", terms_version: 2, business_approved_version: 1 })], now).label, "최종 조건 확인");
  assert.equal(businessNextAction(c, [offer("SELECTED", { final_terms: "조건", business_approved_version: 1 })], now).label, "협업 확인");
  assert.equal(businessNextAction(c, [offer("APPLIED")], now).label, "지원 검토");
  assert.equal(businessNextAction(c, [offer("INTERESTED")], now).label, "후보 확인");
});

test("다른 요청의 제안과 만료 후보는 다음 행동에 섞이지 않는다", () => {
  const c = campaign();
  assert.equal(businessNextAction(c, [offer("INTERESTED", { campaign: campaign("SOURCING", "other") })], now).tab, "requests");
  assert.equal(businessNextAction(c, [offer("INTERESTED", { expires_at: "2026-09-15T12:00:00Z" })], now).tab, "requests");
});

test("종료·완료 요청은 승인이나 후보 선택이 아닌 기록으로 이동한다", () => {
  for (const status of ["CLOSED", "COMPLETED"]) {
    assert.deepEqual(businessNextAction(campaign(status), [offer("SELECTED", { final_terms: "조건" })], now), { tab: "requests", label: "진행 기록 보기" });
  }
});

test("조건 확정된 요청에 다시 승인이나 후보 선택을 안내하지 않는다", () => {
  assert.deepEqual(businessNextAction(campaign("AGREED"), [offer("SELECTED", { final_terms: "조건" }), offer("INTERESTED")], now), { tab: "offers", label: "협업 확인" });
});
