/** 채팅 스레드 목록 표시에 쓰는 순수 헬퍼. React 없이 동작한다. */

export type StageTone = "info" | "warn" | "success" | "neutral";

/** ISO 시각을 목록에 표시할 상대 시간으로 바꾼다. */
export function timeAgo(value: string | null | undefined, now = Date.now()): string {
  if (!value) return "";
  const target = new Date(value).getTime();
  if (Number.isNaN(target)) return "";
  const diff = now - target;
  if (diff < 60_000) return "방금 전";
  if (diff < 3_600_000) return `${Math.floor(diff / 60_000)}분 전`;
  if (diff < 86_400_000) return `${Math.floor(diff / 3_600_000)}시간 전`;
  if (diff < 7 * 86_400_000) return `${Math.floor(diff / 86_400_000)}일 전`;
  const date = new Date(target);
  const sameYear = date.getFullYear() === new Date(now).getFullYear();
  const monthDay = `${date.getMonth() + 1}월 ${date.getDate()}일`;
  return sameYear ? monthDay : `${date.getFullYear()}. ${monthDay}`;
}

const OFFER_STAGES: Record<string, { label: string; tone: StageTone }> = {
  APPLIED: { label: "검토 대기", tone: "info" },
  SENT: { label: "응답 대기", tone: "warn" },
  COUNTER: { label: "조율 중", tone: "warn" },
  INTERESTED: { label: "협의 중", tone: "info" },
  SELECTED: { label: "조건 확정 중", tone: "info" },
  CONFIRMED: { label: "진행 중", tone: "success" },
  DECLINED: { label: "종료", tone: "neutral" },
  WITHDRAWN: { label: "종료", tone: "neutral" },
  EXPIRED: { label: "종료", tone: "neutral" },
};

/** 제안 9개 원시 상태를 목록 뱃지에 쓸 5단계로 묶는다. 모르는 상태는 null. */
export function offerStage(status: string): { label: string; tone: StageTone } | null {
  return OFFER_STAGES[status] || null;
}

const PITCH_PENDING_STATUSES = ["APPLIED", "SENT", "COUNTER", "INTERESTED"];
const HISTORY_STATUSES = ["DECLINED", "WITHDRAWN", "EXPIRED"];
const DONE_CAMPAIGNS = ["CLOSED", "COMPLETED"];

/** 서버 `matching/discovery.py`와 같은 접촉 중 판정. 화면 뱃지와 목록 제외가 공유한다. */
export const CLOSED_OFFER_STATUSES = ["DECLINED", "WITHDRAWN", "EXPIRED"];
export const EXPIRING_OFFER_STATUSES = ["APPLIED", "SENT", "COUNTER", "INTERESTED"];
/** 좌측 패널의 대화 단계. 고정 대화는 이 단계보다 먼저 표시한다. */
export type ChatSectionKey = "active" | "before" | "history";

type ChatSectionOfferLike = { status: string; expires_at: string; campaign: { status: string }; room?: { has_text_message: boolean } | null };

/** 종료를 우선하고, 첫 사람 메시지 또는 조건 확정부터 진행 중으로 배정한다. */
export function chatSectionKey(offer: ChatSectionOfferLike, now = Date.now()): ChatSectionKey {
  const expiredOffer = EXPIRING_OFFER_STATUSES.includes(offer.status) &&
    new Date(offer.expires_at || 0).getTime() <= now;
  if (DONE_CAMPAIGNS.includes(offer.campaign.status) || CLOSED_OFFER_STATUSES.includes(offer.status) || expiredOffer) return "history";
  return offer.status === "CONFIRMED" || offer.room?.has_text_message ? "active" : "before";
}

/** 지난 대화의 결과는 캠페인 전체가 아니라 이 제안의 확정 여부로 먼저 가른다. */
export function offerHistoryResult(offer: { status: string; campaign: { status: string } }): "완료" | "중단" | "무산" {
  if (offer.status !== "CONFIRMED") return "무산";
  return offer.campaign.status === "COMPLETED" ? "완료" : "중단";
}

/** 포투런 상담방은 첫 메시지 또는 의뢰 확정부터 진행 중으로 배정한다. */
export function consultationSectionKey(status: string, hasTextMessage = false): ChatSectionKey {
  if (DONE_CAMPAIGNS.includes(status)) return "history";
  return status === "AGREED" || hasTextMessage ? "active" : "before";
}

type OfferRefLike = { status: string; expires_at: string };

/** 목록에서 접촉 중으로 취급할 제안. 기한이 지난 기한형 상태는 다시 제안할 수 있다. */
export function isOpenOfferRef(ref: OfferRefLike | null | undefined, now = Date.now()): boolean {
  if (!ref || CLOSED_OFFER_STATUSES.includes(ref.status)) return false;
  if (EXPIRING_OFFER_STATUSES.includes(ref.status) && new Date(ref.expires_at).getTime() <= now) return false;
  return true;
}

type PitchOfferLike = { status: string; source: string; expires_at: string; campaign: { status: string } };

/** 수락 전 역제안인지 확인한다. */
export function isPitchPending(offer: PitchOfferLike | null | undefined, now = Date.now()): boolean {
  if (!offer || offer.source !== "CREATOR_PITCHED") return false;
  if (DONE_CAMPAIGNS.includes(offer.campaign.status) || HISTORY_STATUSES.includes(offer.status)) return false;
  if (!PITCH_PENDING_STATUSES.includes(offer.status)) return false;
  return new Date(offer.expires_at).getTime() > now;
}

/** 응답 기한을 목록 뱃지에 쓸 D-day로 바꾼다. 기한이 없으면 null. */
export function dDay(expiresAt: string | null | undefined, now = Date.now()): { label: string; urgent: boolean } | null {
  if (!expiresAt) return null;
  const target = new Date(expiresAt).getTime();
  if (Number.isNaN(target)) return null;
  if (target <= now) return { label: "기한 만료", urgent: true };
  const daysLeft = Math.ceil((target - now) / 86_400_000);
  if (daysLeft <= 1) return { label: "오늘 마감", urgent: true };
  return { label: `D-${daysLeft}`, urgent: daysLeft <= 2 };
}
