import assert from "node:assert/strict";
import test from "node:test";
import { FEE_BOUNDARIES, cpvLabel, feeRangeLabel, feeWonLabel, pplTypeLabel } from "../src/lib/matching-options.ts";

test("희망 PPL 유형 라벨을 찾고 모르는 값은 null을 반환한다", () => {
  assert.equal(pplTypeLabel("BRANDED"), "브랜디드 PPL");
  assert.equal(pplTypeLabel("SHORTS"), "쇼츠 PPL");
  assert.equal(pplTypeLabel("BOGUS"), null);
  assert.equal(pplTypeLabel(null), null);
  assert.equal(pplTypeLabel(undefined), null);
});

test("단일 확정가는 양수만 표시하고 0 이하는 null을 반환한다", () => {
  assert.equal(feeWonLabel(1000000), "1,000,000원");
  assert.equal(feeWonLabel("5000"), "5,000원");
  assert.equal(feeWonLabel(0), null);
  assert.equal(feeWonLabel(-100), null);
  assert.equal(feeWonLabel(null), null);
  assert.equal(feeWonLabel(""), null);
  assert.equal(feeWonLabel("not-a-number"), null);
});

test("CPV는 0도 표시하고 비어 있을 때만 null을 반환한다", () => {
  assert.equal(cpvLabel(125.5), "125.5원/회");
  assert.equal(cpvLabel(0), "0원/회");
  assert.equal(cpvLabel(null), null);
  assert.equal(cpvLabel(""), null);
});

test("금액 범위는 상한 없음·0 하한·동일가 경계를 구분한다", () => {
  assert.equal(feeRangeLabel(1000000, 2000000), "1,000,000~2,000,000원");
  assert.equal(feeRangeLabel(1000000, null), "1,000,000원~");
  assert.equal(feeRangeLabel(0, 2000000), "2,000,000원 이하");
  assert.equal(feeRangeLabel(1500000, 1500000), "1,500,000원");
  assert.equal(feeRangeLabel(0, null), null);
  assert.equal(feeRangeLabel(null, 2000000), null);
  assert.equal(feeRangeLabel(1000000, 0), null);
  assert.equal(feeRangeLabel("", ""), null);
});

test("범위 선택기 경계는 0부터 무한대까지 순서대로 둔다", () => {
  assert.equal(FEE_BOUNDARIES[0].value, "0");
  assert.equal(FEE_BOUNDARIES.at(-1).value, "inf");
  assert.equal(FEE_BOUNDARIES.at(-1).label, "∞");
  const stops = FEE_BOUNDARIES.slice(0, -1).map(item => Number(item.value));
  assert.ok(stops.every(value => Number.isInteger(value) && value >= 0));
  assert.deepEqual([...stops].sort((a, b) => a - b), stops);
});
