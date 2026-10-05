import type { Room, SchedulePlan } from "./matching-api";

export const SCHEDULE_ROWS = [
  { key: "brief_due_at", label: "가이드 전달", actor: "business" },
  { key: "plan_due_at", label: "기획안 제출", actor: "creator" },
  { key: "plan_review_due_at", label: "기획안 검수", actor: "business" },
  { key: "draft_due_at", label: "초안 제출", actor: "creator" },
  { key: "draft_review_due_at", label: "초안 검수", actor: "business" },
  { key: "publication_due_at", label: "공개 확인", actor: "both" },
  { key: "settlement_due_at", label: "외부 지급·수령 확인", actor: "both" },
] as const;
export type ScheduleKey = (typeof SCHEDULE_ROWS)[number]["key"];
export const SCHEDULE_ACTORS = {
  business: "광고주",
  creator: "인플루언서",
  both: "양측 확인",
  operator: "포투런",
  none: "진행 기록",
};
function dateOnly(value: string) {
  return /^\d{4}-\d{2}-\d{2}$/.test(value);
}
function validDay(value: string) {
  const date = new Date(`${value}T00:00:00Z`);
  return Number.isFinite(date.getTime()) && date.toISOString().slice(0, 10) === value;
}
export function scheduleDay(value: string | null): string {
  if (!value) return "";
  if (dateOnly(value)) return validDay(value) ? value : "";
  const date = new Date(value);
  if (!Number.isFinite(date.getTime())) return "";
  return new Date(date.getTime() + 9 * 3600000).toISOString().slice(0, 10);
}
export function scheduleDateLabel(value: string | null): string {
  if (!value) return "기한 미정";
  if (dateOnly(value))
    return validDay(value) ? `${value.replaceAll("-", ".")} · 시간 미정` : "기한 확인 필요";
  const date = new Date(value);
  return Number.isFinite(date.getTime())
    ? new Intl.DateTimeFormat("ko-KR", {
        timeZone: "Asia/Seoul",
        year: "numeric",
        month: "long",
        day: "numeric",
        hour: "2-digit",
        minute: "2-digit",
        hour12: false,
      }).format(date)
    : "기한 확인 필요";
}
// 날짜 경과와 진행 단계는 완료 증거가 아니다. 최신 제출·확인 기록만 읽는다.
export function scheduleCompleted(key: ScheduleKey, room?: Room): boolean {
  if (!room) return false;
  const latest = (kind: string) =>
    room.submissions.filter((item) => item.kind === kind).sort((a, b) => b.version - a.version)[0];
  if (key === "brief_due_at") return Boolean(room.brief?.created_at);
  if (key === "plan_due_at")
    return ["SUBMITTED", "APPROVED"].includes(latest("PLAN")?.status || "");
  if (key === "plan_review_due_at") return latest("PLAN")?.status === "APPROVED";
  if (key === "draft_due_at")
    return ["SUBMITTED", "APPROVED"].includes(latest("DRAFT")?.status || "");
  if (key === "draft_review_due_at") return latest("DRAFT")?.status === "APPROVED";
  if (key === "publication_due_at") return Boolean(room.publication?.confirmed_at);
  return Boolean(room.settlement?.confirmed_at);
}
export function scheduleStatus(
  key: ScheduleKey,
  value: string | null,
  room?: Room,
  now = Date.now(),
): "completed" | "overdue" | "scheduled" | "undated" {
  if (scheduleCompleted(key, room)) return "completed";
  if (!value || !scheduleDay(value)) return "undated";
  const end = /^\d{4}-\d{2}-\d{2}$/.test(value)
    ? Date.parse(`${value}T23:59:59.999+09:00`)
    : Date.parse(value);
  return end < now ? "overdue" : "scheduled";
}
export function monthDays(month: string): string[] {
  const [year, index] = month.split("-").map(Number);
  const first = new Date(Date.UTC(year, index - 1, 1));
  const start = first.getTime() - first.getUTCDay() * 86400000;
  const count =
    Math.ceil((first.getUTCDay() + new Date(Date.UTC(year, index, 0)).getUTCDate()) / 7) * 7;
  return Array.from({ length: count }, (_, i) =>
    new Date(start + i * 86400000).toISOString().slice(0, 10),
  );
}
export function moveMonth(month: string, delta: number): string {
  const [year, index] = month.split("-").map(Number);
  return new Date(Date.UTC(year, index - 1 + delta, 1)).toISOString().slice(0, 7);
}
export function planVersion(pending: SchedulePlan | null, effective: SchedulePlan | null) {
  return pending?.version || effective?.version || 0;
}
