import assert from "node:assert/strict";
import test from "node:test";
import { collaborationGate } from "../src/lib/collaboration-eligibility.ts";

test("매칭 참여 안내는 채널 연결과 프로필 확인 상태를 구분한다", () => {
  assert.equal(collaborationGate(0, []), "connect");
  assert.equal(collaborationGate(1, []), "checking");
  assert.equal(collaborationGate(1, [{ status: "checking" }]), "checking");
  assert.equal(collaborationGate(1, [{ status: "ready", eligible: false }]), "setup");
  assert.equal(collaborationGate(1, [{ status: "error" }]), "error");
  assert.equal(collaborationGate(1, [{ status: "ready", eligible: true }]), "eligible");
});

test("참여 가능한 채널이 하나라도 있으면 다른 채널의 확인 실패가 폼을 막지 않는다", () => {
  assert.equal(collaborationGate(2, [
    { status: "ready", eligible: true },
    { status: "error" },
  ]), "eligible");
});
