import assert from "node:assert/strict";
import test from "node:test";
import {
  briefById,
  isNearBottom,
  latestSubmission,
  mergeRoomMessages,
  mergeRoomContext,
  parseTimecode,
  prepareMessage,
  reviewTarget,
  submissionAction,
} from "../src/lib/room-workflow.ts";

test("과거 가이드 카드와 구 버전 API의 현재 가이드는 정확한 버전을 연다", () => {
  const current = { id: 2, version: 2 };
  const old = { id: 1, version: 1 };
  assert.equal(briefById({ brief: current, briefs: [current, old] }, 1), old);
  assert.equal(briefById({ brief: current }, 2), current);
  assert.equal(briefById({ brief: current }, 1), null);
  assert.equal(briefById({ brief: null }, 1), null);
});

test("기획안 승인 후 다음 제출은 초안이며 최신 반려된 기획안은 다시 제출한다", () => {
  const plan = { id: 1, kind: "PLAN", version: 1, status: "APPROVED" };
  assert.equal(submissionAction({ submissions: [] }), "submit_plan");
  assert.equal(submissionAction({ submissions: [plan] }), "submit_draft");
  const rejected = { ...plan, id: 2, version: 2, status: "CHANGES_REQUESTED" };
  assert.equal(submissionAction({ submissions: [rejected, plan] }), "submit_plan");
  assert.equal(latestSubmission([rejected, plan], "PLAN"), rejected);
  assert.equal(reviewTarget({ submissions: [plan, { ...rejected, status: "SUBMITTED" }] }).id, 2);
});

test("과거 대화를 읽는 동안은 자동으로 하단 이동하지 않는다", () => {
  assert.equal(isNearBottom({ scrollHeight: 2000, clientHeight: 600, scrollTop: 900 }), false);
  assert.equal(isNearBottom({ scrollHeight: 2000, clientHeight: 600, scrollTop: 1360 }), true);
});

test("응답 유실 후 첨부 메시지 재시도는 같은 키와 본문을 사용한다", () => {
  const pending = prepareMessage(null, " 초안입니다 ", ["file-1"], () => "first-key");
  assert.deepEqual(pending, { client_key: "first-key", text: "초안입니다", file_ids: ["file-1"] });
  assert.equal(
    prepareMessage(pending, "바뀐 본문", [], () => "wrong-key"),
    pending,
  );
});

test("검수 타임코드는 올바른 분·초와 서버 범위만 허용한다", () => {
  assert.equal(parseTimecode("1:23"), 83);
  assert.equal(parseTimecode("1:02:03"), 3723);
  assert.equal(parseTimecode("83"), 83);
  for (const invalid of ["", "1:99", "-2", "NaN", "999999", "1::2", "2.5"])
    assert.equal(parseTimecode(invalid), null);
});

test("새 메시지·응답 재시도·과거 페이지가 겹쳐도 한 번 표시하고 최신 응답을 쓴다", () => {
  const first = { id: 1, text: "첫 메시지" };
  const old = { id: 3, text: "이전 응답" };
  const updated = { id: 3, text: "최신 응답" };
  const page = [old, first];
  const incoming = [{ id: 2, text: "중간 메시지" }, updated];
  const merged = mergeRoomMessages(page, incoming, [updated]);
  assert.deepEqual(
    merged.map((message) => message.id),
    [1, 2, 3],
  );
  assert.equal(merged[2], updated);
  assert.deepEqual(page, [old, first]);
  assert.deepEqual(incoming, [{ id: 2, text: "중간 메시지" }, updated]);
  assert.equal(mergeRoomMessages([old], [updated])[0], updated);
  assert.equal(mergeRoomMessages([updated], [old])[0], old);
  assert.deepEqual(mergeRoomMessages(), []);
});

test("과거 기록 페이지는 현재 작업과 검수 갱신을 유지하며 중복을 합친다", () => {
  const room = {
    brief: { id: 5 },
    briefs: [{ id: 5 }],
    submissions: [{ id: 3, status: "SUBMITTED" }],
    history: { brief_before: 4, submission_before: 2 },
  };
  const next = mergeRoomContext(room, {
    briefs: [{ id: 1 }],
    submissions: [{ id: 1 }, { id: 3, status: "APPROVED" }],
    history: { brief_before: null, submission_before: null },
  });
  assert.equal(next.brief, room.brief);
  assert.deepEqual(
    next.briefs.map((row) => row.id),
    [5, 1],
  );
  assert.equal(next.submissions.length, 2);
  assert.equal(next.submissions.find((row) => row.id === 3).status, "APPROVED");
  assert.equal(next.history.brief_before, null);
  assert.equal(room.submissions[0].status, "SUBMITTED");
});

test("인용 대상은 전송 키와 함께 고정되어 결과 불명 재시도에도 바뀌지 않는다", () => {
  const pending = prepareMessage(null, "정정", [], () => "reply-key", 42);
  assert.equal(pending.reply_to, 42);
  assert.equal(
    prepareMessage(pending, "수정", [], () => "new-key", 99),
    pending,
  );
  assert.equal(pending.reply_to, 42);
});
