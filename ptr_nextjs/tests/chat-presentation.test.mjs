import assert from "node:assert/strict";
import test from "node:test";
import { offerFeeLines, submissionAction, threadIdentity } from "../src/lib/chat-presentation.ts";

test("제안과 희망 보수를 비교하고 최신 조건안의 금액을 최초 제안으로 표시하지 않는다", () => {
  const offer = {
    status: "APPLIED",
    final_terms: "",
    terms_version: 0,
    proposed_fee_min: 800000,
    proposed_fee_max: 800000,
    creator_fee: 912345,
  };
  assert.deepEqual(
    offerFeeLines(offer).map((x) => x.label),
    ["광고주 제안", "인플루언서 희망"],
  );
  assert.match(offerFeeLines(offer)[1].value, /912,345/);
  assert.equal(
    offerFeeLines({ ...offer, status: "SELECTED", final_terms: "조건", terms_version: 2 })[0].label,
    "최종 조건안 v2 · 아직 합의 전",
  );
  assert.equal(offerFeeLines({ ...offer, status: "CONFIRMED" })[0].label, "합의 보수");
  assert.equal(
    offerFeeLines({
      ...offer,
      creator_fee: null,
      proposed_fee_min: null,
      proposed_fee_max: null,
    })[0].value,
    "보수 미정",
  );
});
test("제출 메타데이터가 없으면 선택 폼, 있으면 지정 폼을 연다", () => {
  assert.equal(submissionAction({ key: "submit_work" }), "submit_work");
  assert.equal(submissionAction({ key: "submit_work", submission_kind: "DRAFT" }), "submit_draft");
  assert.equal(submissionAction({ key: "submit_work", submission_kind: "PLAN" }), "submit_plan");
  assert.equal(
    threadIdentity({ title: "기업", subtitle: "제품 · 내 채널" }),
    "기업 · 제품 · 내 채널",
  );
});
