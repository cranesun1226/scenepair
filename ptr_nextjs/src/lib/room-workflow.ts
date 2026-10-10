import type { Room, RoomContext, RoomMessage, Submission } from "./matching-api";

/** 구 버전 서버가 과거 목록을 주지 않아도 현재 가이드 카드는 열 수 있다. */
export function briefById(room: Pick<Room, "brief" | "briefs">, id: unknown) {
  return room.briefs?.find((item) => item.id === id) || (room.brief?.id === id ? room.brief : null);
}

export function latestSubmission(submissions: Submission[], kind: string) {
  return submissions
    .filter((item) => item.kind === kind)
    .reduce<Submission | undefined>(
      (latest, item) => (!latest || item.version > latest.version ? item : latest),
      undefined,
    );
}

/** 가이드 확인 후, 기획안 승인까지 기획안을 제출하고 이후 영상 초안을 제출한다. */
export function submissionAction(room: Pick<Room, "submissions">): "submit_plan" | "submit_draft" {
  return latestSubmission(room.submissions, "PLAN")?.status === "APPROVED"
    ? "submit_draft"
    : "submit_plan";
}

export function reviewTarget(room: Pick<Room, "submissions">): Submission | undefined {
  return room.submissions
    .filter((item) => item.status === "SUBMITTED")
    .sort(
      (a, b) => (a.kind === "PLAN" ? 0 : 1) - (b.kind === "PLAN" ? 0 : 1) || b.version - a.version,
    )[0];
}

export function isNearBottom(
  scroll: { scrollHeight: number; clientHeight: number; scrollTop: number },
  threshold = 64,
) {
  return scroll.scrollHeight - scroll.clientHeight - scroll.scrollTop <= threshold;
}

export function parseTimecode(value: string): number | null {
  const trimmed = value.trim();
  if (!trimmed) return null;
  const parts = trimmed.split(":");
  if (parts.length > 3 || parts.some((part) => !/^\d+$/.test(part))) return null;
  const numbers = parts.map(Number);
  if (numbers.slice(1).some((part) => part >= 60)) return null;
  const seconds = numbers.reduce((total, part) => total * 60 + part, 0);
  return Number.isSafeInteger(seconds) && seconds <= 86400 ? seconds : null;
}

export type PendingMessage = {
  client_key: string;
  text: string;
  file_ids: string[];
  reply_to?: number;
};
/** 전송이 실패하면 동일한 페이로드와 키를 유지해 응답 유실 후 재시도를 안전하게 한다. */
export function prepareMessage(
  previous: PendingMessage | null,
  text: string,
  fileIds: string[],
  createKey: () => string,
  replyTo?: number,
): PendingMessage {
  if (previous) return previous;
  return {
    client_key: createKey(),
    text: text.trim(),
    file_ids: [...fileIds],
    ...(replyTo ? { reply_to: replyTo } : {}),
  };
}

/** 뒤에 받은 동일 ID 메시지를 우선하며 대화 순서와 기존 입력 배열을 보존한다. */
export function mergeRoomMessages(...pages: RoomMessage[][]): RoomMessage[] {
  return Array.from(new Map(pages.flat().map((message) => [message.id, message])).values()).sort(
    (a, b) => a.id - b.id,
  );
}

/** 과거 페이지를 유지하고 같은 기록은 뒤에 받은 검수 상태로 갱신한다. */
export function mergeRoomContext(room: Room, context: Partial<RoomContext>): Room {
  return {
    ...room,
    briefs: Array.from(
      new Map(
        [...(room.briefs || []), ...(context.briefs || [])].map((row) => [row.id, row]),
      ).values(),
    ),
    submissions: Array.from(
      new Map(
        [...(room.submissions || []), ...(context.submissions || [])].map((row) => [row.id, row]),
      ).values(),
    ),
    history: context.history ?? room.history,
  };
}
