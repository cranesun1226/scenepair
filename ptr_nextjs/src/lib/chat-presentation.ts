import type { NextAction, Offer } from "./matching-api";
import { feeRangeLabel, feeWonLabel } from "./matching-options.ts";

type FeeOffer = Pick<
  Offer,
  | "status"
  | "final_terms"
  | "terms_version"
  | "proposed_fee_min"
  | "proposed_fee_max"
  | "creator_fee"
>;
export function offerFeeLines(offer: FeeOffer): { label: string; value: string }[] {
  if (offer.status === "CONFIRMED")
    return [{ label: "합의 보수", value: feeWonLabel(offer.creator_fee) || "보수 미정" }];
  if (offer.final_terms)
    return [
      {
        label: `최종 조건안 v${offer.terms_version} · 아직 합의 전`,
        value: feeWonLabel(offer.creator_fee) || "보수 미정",
      },
    ];
  const lines = [];
  const proposed = feeRangeLabel(offer.proposed_fee_min, offer.proposed_fee_max);
  const wanted = feeWonLabel(offer.creator_fee);
  if (proposed) lines.push({ label: "광고주 제안", value: proposed });
  if (wanted) lines.push({ label: "인플루언서 희망", value: wanted });
  return lines.length ? lines : [{ label: "보수 협의 중", value: "보수 미정" }];
}
export function submissionAction(action: Pick<NextAction, "key" | "submission_kind">): string {
  return action.key === "submit_work" && action.submission_kind
    ? action.submission_kind === "PLAN"
      ? "submit_plan"
      : "submit_draft"
    : action.key;
}
export function threadIdentity(item: { title: string; subtitle: string }): string {
  return [item.title, item.subtitle].filter(Boolean).join(" · ");
}
