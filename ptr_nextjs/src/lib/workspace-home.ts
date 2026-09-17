import type { Campaign, Offer } from "./matching-api";

export function groupCreatorOffers(offers: Offer[], now: number) {
  const proposals: Offer[] = [];
  const ongoing: Offer[] = [];
  const history: Offer[] = [];
  for (const offer of offers) {
    const ended = ["CLOSED", "COMPLETED"].includes(offer.campaign.status);
    if (!ended && ["SELECTED", "CONFIRMED"].includes(offer.status)) ongoing.push(offer);
    else if (!ended && offer.campaign.status !== "AGREED" && ["APPLIED", "SENT", "COUNTER", "INTERESTED"].includes(offer.status) && new Date(offer.expires_at).getTime() > now) proposals.push(offer);
    else history.push(offer);
  }
  return { proposals, ongoing, history };
}

export function businessNextAction(campaign: Campaign, offers: Offer[], now: number) {
  const related = offers.filter(offer => offer.campaign.id === campaign.id);
  if (["CLOSED", "COMPLETED"].includes(campaign.status)) return { tab: "requests", label: "진행 기록 보기" };
  if (campaign.status === "AGREED") return { tab: "offers", label: "협업 확인" };
  if (related.some(offer => offer.status === "SELECTED" && offer.final_terms && offer.business_approved_version !== offer.terms_version)) return { tab: "offers", label: "최종 조건 확인" };
  if (related.some(offer => offer.status === "APPLIED" && new Date(offer.expires_at).getTime() > now)) return { tab: "offers", label: "지원 검토" };
  if (related.some(offer => offer.status === "INTERESTED" && new Date(offer.expires_at).getTime() > now)) return { tab: "offers", label: "후보 확인" };
  if (["DRAFT", "NEEDS_INFO"].includes(campaign.status)) return { tab: "requests", compose: true, label: campaign.status === "DRAFT" ? "요청 이어쓰기" : "조건 보완하기" };
  if (related.some(offer => ["SELECTED", "CONFIRMED"].includes(offer.status))) return { tab: "offers", label: "협업 확인" };
  return { tab: "requests", label: "진행 안내 확인" };
}
