import type { Campaign } from "./matching-api";
import {
  CAMPAIGN_OBJECTIVES,
  COMPETITOR_LIMIT,
  PPL_TYPES,
  SECONDARY_USE,
  composeAudience,
  composeRights,
  composeSchedule,
  parseAudience,
  parseRights,
  parseSchedule,
} from "./matching-options";

export type DraftState = {
  brand: string; productUrl: string; objective: string; desiredPplType: string;
  audienceAges: string[]; audienceGender: string;
  scheduleType: string; scheduleDate: string; scheduleFrom: string; scheduleUntil: string;
  scheduleFallback: string;
  budgetMin: string; budgetMax: string; revisions: number;
  deliverables: string; rightsUse: string; rightsCompetitor: string;
  legacy: string[];
};

export const emptyDraft: DraftState = {
  brand: "", productUrl: "", objective: "", desiredPplType: "",
  audienceAges: [], audienceGender: "전체",
  scheduleType: "FLEXIBLE", scheduleDate: "", scheduleFrom: "", scheduleUntil: "",
  scheduleFallback: "",
  budgetMin: "", budgetMax: "", revisions: 1,
  deliverables: "", rightsUse: "없음", rightsCompetitor: "없음",
  legacy: [],
};

export function toDraft(campaign: Campaign): DraftState {
  const audience = parseAudience(campaign.audience);
  const schedule = parseSchedule(campaign.schedule);
  const rights = parseRights(campaign.rights);
  const legacy = [audience.legacy, schedule.legacy, rights.legacy].filter((item): item is string => !!item);
  return {
    brand: campaign.brand, productUrl: campaign.product_url,
    objective: CAMPAIGN_OBJECTIVES.includes(campaign.objective) ? campaign.objective : "",
    desiredPplType: PPL_TYPES.some(type => type.value === campaign.desired_ppl_type) ? campaign.desired_ppl_type! : "",
    audienceAges: audience.ages, audienceGender: audience.gender,
    scheduleType: schedule.type, scheduleDate: schedule.date, scheduleFrom: schedule.from, scheduleUntil: schedule.until,
    scheduleFallback: schedule.legacy || "",
    budgetMin: campaign.budget_min ? String(campaign.budget_min) : "",
    budgetMax: campaign.budget_max ? String(campaign.budget_max) : "",
    revisions: campaign.revisions,
    deliverables: campaign.deliverables,
    rightsUse: SECONDARY_USE.includes(rights.use) ? rights.use : "협의",
    rightsCompetitor: COMPETITOR_LIMIT.includes(rights.competitor) ? rights.competitor : "없음",
    legacy,
  };
}

export function draftPayload(draft: DraftState) {
  return {
    brand: draft.brand,
    product_url: draft.productUrl,
    objective: draft.objective,
    desired_ppl_type: draft.desiredPplType,
    audience: composeAudience({ ages: draft.audienceAges, gender: draft.audienceGender }),
    budget_min: draft.budgetMin.trim() ? Number(draft.budgetMin) : 0,
    budget_max: draft.budgetMax.trim() ? Number(draft.budgetMax) : 0,
    schedule: composeSchedule({ type: draft.scheduleType, date: draft.scheduleDate, from: draft.scheduleFrom, until: draft.scheduleUntil }) || draft.scheduleFallback,
    deliverables: draft.deliverables,
    rights: composeRights({ use: draft.rightsUse, competitor: draft.rightsCompetitor }),
    revisions: draft.revisions,
  };
}

export type CampaignDraftPayload = ReturnType<typeof draftPayload>;


export const CAMPAIGN_SECTIONS = ["기본 정보", "목표·시청자·일정", "예산", "산출물·권리"];
export const FIELD_SECTION: Record<string, number> = { brand: 0, product_url: 0, objective: 1, desired_ppl_type: 1, schedule: 1, budget_min: 2, budget_max: 2, revisions: 2, deliverables: 3, rights: 3 };
export function validateCampaignDraft(draft: DraftState, complete: boolean): Record<string, string> {
  const errors: Record<string, string> = {};
  if (complete && !draft.brand.trim()) errors.brand = "브랜드·제품을 입력해 주세요.";
  if (draft.brand.length > 120) errors.brand = "브랜드·제품은 120자 이하로 입력해 주세요.";
  if (draft.productUrl.trim()) {
    try { const url = new URL(draft.productUrl); if (!["https:", "http:"].includes(url.protocol)) throw new Error(); }
    catch { errors.product_url = "http:// 또는 https://로 시작하는 제품 주소를 입력해 주세요."; }
  }
  if (complete && !CAMPAIGN_OBJECTIVES.includes(draft.objective)) errors.objective = "캠페인 목표를 선택해 주세요.";
  if (complete && !PPL_TYPES.some(type => type.value === draft.desiredPplType)) errors.desired_ppl_type = "PPL 유형을 선택해 주세요.";
  const validDate = (value: string) => /^\d{4}-\d{2}-\d{2}$/.test(value) && Number.isFinite(Date.parse(value)) && new Date(value).toISOString().slice(0, 10) === value;
  if (draft.scheduleType === "DATE" && (complete || draft.scheduleDate) && !validDate(draft.scheduleDate)) errors.schedule = "게시 희망일을 입력해 주세요.";
  if (draft.scheduleType === "RANGE" && (complete || draft.scheduleFrom || draft.scheduleUntil) && (!validDate(draft.scheduleFrom) || !validDate(draft.scheduleUntil) || draft.scheduleFrom > draft.scheduleUntil)) errors.schedule = "시작일과 종료일을 올바른 순서로 입력해 주세요.";
  if (complete && !["DATE", "RANGE", "FLEXIBLE"].includes(draft.scheduleType)) errors.schedule = "희망 일정을 선택하거나 협의로 지정해 주세요.";
  for (const [field, value] of [["budget_min", draft.budgetMin], ["budget_max", draft.budgetMax]]) {
    if (!value.trim() && !complete) continue;
    if (!/^\d+$/.test(value.trim()) || !Number.isSafeInteger(Number(value)) || Number(value) < (complete ? 1 : 0)) errors[field] = complete ? "예산은 1원 이상, 정확하게 처리할 수 있는 범위의 정수로 입력해 주세요." : "예산은 0 이상의 정수로 입력해 주세요.";
  }
  if (!errors.budget_min && !errors.budget_max && draft.budgetMin !== "" && draft.budgetMax !== "" && Number(draft.budgetMax) < Number(draft.budgetMin)) errors.budget_max = "최대 예산은 최소 예산 이상이어야 합니다.";
  if (complete && !draft.deliverables.trim()) errors.deliverables = "산출물과 필수 메시지를 입력해 주세요.";
  if (draft.deliverables.length > 5000) errors.deliverables = "산출물은 5,000자 이하로 입력해 주세요.";
  if (!Number.isInteger(draft.revisions) || draft.revisions < 0 || draft.revisions > 20) errors.revisions = "수정 횟수는 0~20회로 입력해 주세요.";
  return errors;
}
