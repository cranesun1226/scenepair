import {
  ApiError,
  message,
  redirectHomeIfLoginRequired,
  resetProtectedState,
  responseErrorCode,
  type Report,
} from "./creator-api";
import { invalidateApiCache, readApi, type ApiReadCache } from "./api-read.ts";

import type { LegalState } from "./legal";
export type Business = {
  legal_verification?: {
    registration_number: string;
    registered_representative: string;
    verified: boolean;
  };
  advertiser_id?: string | null;
  description?: string;
  products?: string;
  logo_url?: string | null;
  name: string;
  website: string;
  pending_website: string;
  representative: string;
  login_email: string;
  contact_phone: string;
  contact_email: string;
  waitlist_requested_at: string | null;
  status: string;
  status_label: string;
  verified: boolean;
  review_note: string;
  needs_onboarding?: boolean;
  has_credit_history?: boolean;
};
export type ContactInfo = {
  email: string;
  email_enabled: boolean;
  email_verified: boolean;
  email_available: boolean;
};
export type BusinessSession = {
  unified_auth?: boolean;
  legal_state?: LegalState;
  user: { name: string } | null;
  analytics_id?: string | null;
  business: Business | null;
  pending_enrollment?: { email: string; email_verified: boolean } | null;
  csrf_token: string;
  oauth_configured: boolean;
  password_auth: boolean;
  email_verified: boolean;
  needs_password_setup: boolean;
  contact: ContactInfo;
};
export type NextAction = {
  label: string;
  actor: "business" | "creator" | "operator" | "none";
  due_at: string | null;
  key: string;
  due_label?: string;
  submission_kind?: "PLAN" | "DRAFT";
};
export type ThreadSummary = {
  id: string;
  kind: "offer" | "inquiry";
  section: "active" | "before" | "history";
  title: string;
  subtitle: string;
  image: string | null;
  company: boolean;
  status: string;
  stage: string;
  stage_tone: "info" | "warn" | "success" | "neutral";
  result: string;
  mine: boolean;
  due_at: string | null;
  last_text: string;
  last_at: string | null;
  unread: number;
  next_action: NextAction;
  pinned: boolean;
};
export type RoomFile = { id: string; filename: string; size: number };
export type ReplyQuote = { id: number; side: string; text: string };
export type RoomMessage = {
  reply_to?: ReplyQuote | null;
  id: number;
  kind: "TEXT" | "SYSTEM" | "CARD";
  side: string;
  text: string;
  payload: Record<string, unknown>;
  mine: boolean;
  created_at: string;
};
export type ReviewComment = {
  id: number;
  seconds: number | null;
  kind: string;
  text: string;
  side: string;
  resolved: boolean;
  created_at: string;
};
export type Submission = {
  id: number;
  kind: string;
  version: number;
  url: string;
  note: string;
  status: string;
  status_label: string;
  review_note: string;
  reviewed_at: string | null;
  created_at: string;
  comments: ReviewComment[];
};
export type Brief = {
  id: number;
  version: number;
  key_points: string;
  required: string;
  forbidden: string;
  notes: string;
  created_by_side: string;
  acknowledged_at: string | null;
  created_at: string;
};
export type Publication = {
  url: string;
  video_id: string;
  metrics: Record<string, number>;
  metrics_at: string | null;
  published_at: string | null;
  checks: Record<string, boolean>;
  confirmed_at: string | null;
};
export type Settlement = {
  status: string;
  status_label: string;
  amount: number | null;
  note: string;
  reported_at: string | null;
  confirmed_at: string | null;
};
export type RoomContext = {
  briefs: Brief[];
  submissions: Submission[];
  history?: { brief_before: number | null; submission_before: number | null };
};

export type Room = {
  record_tools?: boolean;
  personal_archive?: boolean;
  archived?: boolean;
  open: boolean;
  conversation_open?: boolean;
  followup_at?: string | null;
  new_proposal_target?: { advertiser_id: string; channel_id: string } | null;
  can_send?: boolean;
  send_block_reason?: string;
  progress: string;
  progress_label: string;
  messages: RoomMessage[];
  last_id: number;
  last_read: number;
  peer_last_read: number;
  has_more: boolean;
  has_newer?: boolean;
  metrics_access?: ChannelAccess;
  unread: number;
  actions: string[];
  brief: Brief | null;
  briefs?: Brief[];
  history?: RoomContext["history"];
  submissions: Submission[];
  publication: Publication | null;
  settlement: Settlement | null;
};
export type RoomSummary = {
  open: boolean;
  progress: string;
  progress_label: string;
  unread: number;
  last_text: string;
  last_at: string | null;
  has_text_message: boolean;
};
export type SchedulePlan = {
  version: number;
  confirmed: boolean;
  business_approved: boolean;
  creator_approved: boolean;
  mine_approved: boolean;
  note: string;
  created_at: string;
  brief_due_at: string | null;
  plan_due_at: string | null;
  plan_review_due_at: string | null;
  draft_due_at: string | null;
  draft_review_due_at: string | null;
  publication_due_at: string | null;
  settlement_due_at: string | null;
};
export type Offer = {
  access?: ChannelAccess;
  company_logo_url?: string | null;
  company_website?: string;
  channel_thumbnail?: string | null;
  id: string;
  updated_at: string;
  advertiser: Advertiser;
  collaboration: CollaborationTerms;
  available_ppl_types: string[];
  member_ready: boolean;
  delivery_status: "RECEIVED" | "DELIVERED" | "RESPONDED" | "NEGOTIATING";
  delivered_at: string | null;
  responded_at: string | null;
  closed_at: string | null;
  company_name: string;
  channel_title: string;
  channel_youtube_id: string | null;
  status: string;
  status_label: string;
  source: string;
  source_label: string;
  creator_reputation: CreatorReputation | null;
  proposed_fee_min: number;
  proposed_fee_max: number | null;
  creator_fee: number | null;
  ppl_type: string | null;
  ppl_type_label: string | null;
  idea: string;
  available_schedule: string;
  operator_note: string;
  business_note: string;
  expires_at: string | null;
  shared_fields: string[];
  reports: Record<string, Report>;
  final_terms: string;
  terms_version: number;
  business_approved_version: number;
  creator_approved_version: number;
  contact_consent: boolean;
  contacts: { business: string; creator: string } | null;
  room: RoomSummary | null;
  next_action: NextAction;
  schedule_effective: SchedulePlan | null;
  schedule_pending: SchedulePlan | null;
};
export type CreatorReputation = { completed_collabs: number; active_collabs: number };
export type CreatorProposal = {
  offer_id: string;
  status: string;
  status_label: string;
  source: string;
  expires_at: string;
};
export type BusinessCreator = {
  eligible?: boolean;
  listed?: boolean;
  contact_thread?: ContactThread | null;
  target_share?: number | null;
  target_cpv?: number | null;
  channel_id: string;
  title: string;
  youtube_id: string;
  thumbnail: string;
  country: string;
  subscriber_count: number | string | null;
  video_count: number | string | null;
  view_count: number | string | null;
  ppl_type: string;
  ppl_type_label: string;
  price: number | null;
  avg_views: number | null;
  cpv: number | null;
  reputation: CreatorReputation;
  my_proposal: CreatorProposal | null;
};
export type ChannelAccess = {
  state: "FREE" | "LOCKED" | "ACTIVE" | "EXPIRED";
  expires_at: string | null;
};
export type CreatorPrice = {
  ppl_type: string;
  ppl_type_label: string;
  price: number;
  cpv: number | null;
  target_cpv?: number | null;
};
export type BusinessCreatorDetail = {
  eligible?: boolean;
  listed?: boolean;
  channel_id: string;
  title: string;
  youtube_id: string;
  thumbnail: string;
  country: string;
  subscriber_count: number | string | null;
  video_count: number | string | null;
  view_count: number | string | null;
  avg_views: number | null;
  prices: CreatorPrice[];
  reputation: CreatorReputation;
  my_proposal: CreatorProposal | null;
};
export type CreatorChannel = BusinessCreatorDetail & {
  avg_views_at: string | null;
  target_share?: number | null;
  target_cpv?: number | null;
  primary_ppl_type?: string | null;
  reports?: Record<string, Report>;
  videos?: {
    title: string;
    youtube_id: string;
    view_count: number | string | null;
    published_at: string | null;
  }[];
};
export type DirectoryPitch = {
  offer_id: string;
  channel_id: string;
  status: string;
  status_label: string;
  expires_at: string;
};
export type AdvertiserSourceLink = { url: string; source: "DESCRIPTION" | "CREATOR_COMMENT" };
export type AdvertisingEvidence = {
  source: string;
  source_label: string;
  url: string;
  title: string;
  channel_name: string;
  published_on: string | null;
  checked_on: string;
  brand?: string;
  product?: string;
  /** 자동 확인 근거의 홍보 대상 키워드. 고정 분류가 아니다. */
  keywords?: string[];
  verification?: "AUTOMATIC" | "REVIEWED";
  video_id?: string;
  products?: string[];
  source_links?: AdvertiserSourceLink[];
  promoted_names?: string[];
};
export type MatchingNotification = {
  id: number;
  text: string;
  target: string;
  read_at: string | null;
  created_at: string;
};
export type Collaboration = {
  available: boolean;
  eligible: boolean;
  eligible_for_pitch: boolean;
  registered: boolean;
  listed: boolean;
  prices: Record<string, number>;
  analytics_enabled: boolean;
  analytics_consented: boolean;
};

export async function matchingApi<T>(
  path: string,
  csrf?: string,
  data?: unknown,
  signal?: AbortSignal,
  readCache?: ApiReadCache,
): Promise<T> {
  const form = data instanceof FormData;
  const response = csrf
    ? await fetch(`/api/${path}`, {
        method: csrf ? "POST" : "GET",
        credentials: "same-origin",
        cache: "no-store",
        signal,
        headers: csrf
          ? { "X-CSRFToken": csrf, ...(form ? {} : { "Content-Type": "application/json" }) }
          : undefined,
        body: csrf ? (form ? data : JSON.stringify(data || {})) : undefined,
      })
    : undefined;
  const result = response
    ? { response, payload: await response.json().catch(() => null) }
    : await readApi(`/api/${path}`, signal, readCache);
  const payload: unknown = result.payload;
  if (!result.response.ok || !payload || typeof payload !== "object") {
    const code = responseErrorCode(payload);
    redirectHomeIfLoginRequired(code);
    if (payload === null)
      throw new ApiError(
        code,
        "서비스에 연결하지 못했습니다. 잠시 후 다시 시도해 주세요.",
        undefined,
        result.response,
      );
    const detail = (payload as { detail?: unknown }).detail;
    throw new ApiError(
      code,
      typeof detail === "string" && detail ? detail : message(code),
      (payload as { field_errors?: unknown }).field_errors,
      result.response,
    );
  }
  if (
    csrf &&
    ["business/auth/logout/", "business/account/withdraw/", "account/withdraw/"].includes(path)
  )
    resetProtectedState();
  else if (csrf) invalidateApiCache();
  return payload as T;
}

export type ContactThread = { kind: "offer" | "inquiry"; id: string };
export type DiscoveryTarget = {
  channel_id: string;
  advertiser_id?: string;
  ppl_type?: string | null;
};
export type InquiryContext = DiscoveryTarget & {
  company_logo_url?: string | null;
  channel_thumbnail?: string | null;
  advertiser_id: string;
  company_name: string;
  company_account_linked?: boolean;
  company_delivery_available?: boolean;
  company_website: string;
  channel_title: string;
  channel_youtube_id: string;
  ppl_type_label: string | null;
  reference_price: number | null;
};
export type Inquiry = InquiryContext & {
  id: string;
  status: "OPEN" | "CLOSED" | "LINKED";
  open: boolean;
  replied: boolean;
  expires_at: string | null;
  updated_at: string;
  thread: ContactThread;
  room: { unread: number; last_text: string; last_at: string | null };
};
export type InquiryRoom = Pick<
  Room,
  | "open"
  | "record_tools"
  | "personal_archive"
  | "archived"
  | "can_send"
  | "send_block_reason"
  | "messages"
  | "last_id"
  | "last_read"
  | "peer_last_read"
  | "has_more"
  | "unread"
>;

export type Advertiser = {
  origin?: "MANUAL" | "YOUTUBE";
  id: string;
  name: string;
  website: string;
  description: string;
  products: string;
  logo_url: string | null;
  account_linked?: boolean;
  delivery_available?: boolean;
  eligible: boolean;
  /** 목록 응답에만 있다. 표시 가능한 YouTube PPL 근거 수와 최근 확인일. */
  ppl_videos?: number;
  last_ppl_checked_on?: string | null;
  /** 목록 응답의 대표 키워드와, 검색할 때 이 광고주가 나온 이유. */
  keywords?: string[];
  match?: SearchMatch | null;
  evidence: AdvertisingEvidence[];
  my_pitch?: DirectoryPitch | null;
  contact_thread?: ContactThread | null;
};
export type AdvertiserBrief = {
  id: string;
  name: string;
  logo_url: string | null;
  origin?: "MANUAL" | "YOUTUBE";
};
export type VideoAdvertiser = AdvertiserBrief & {
  promoted_names: string[];
  products: string[];
  keywords: string[];
  source_links: AdvertiserSourceLink[];
};
export type SearchMatch = {
  field: "name" | "brand" | "keyword" | "product" | "title" | "description";
  value: string;
};
export type PplVideo = AdvertisingEvidence & {
  video_id?: string;
  confirmed_at: string;
  /** 이전 API 응답도 읽되 새 응답은 영상 속 광고주 전체를 전달한다. */
  advertiser: AdvertiserBrief;
  advertisers?: VideoAdvertiser[];
};
export type HomeCategory = {
  id: string;
  label: string;
  default: boolean;
  videos: number;
  channels: number;
};
export type HomeRankingPage = {
  items: HomeBrand[];
  total: number;
  next_offset: number | null;
};
export type HomeMarket = {
  rankings?: Record<"channels" | "videos", HomeRankingPage>;
  categories?: HomeCategory[];
  category_version?: number;
  /** 현재 공개 가능한 전체 이력의 고유 광고주·채널 수. 이전 API에서는 생략된다. */
  advertisers?: number;
  channels?: number;
  videos: number;
  published_from: string | null;
  published_to: string | null;
  undated_videos: number;
  keyword_videos: number;
  brands: HomeBrand[];
  brands_by_videos: HomeBrand[];
  topics: { keyword: string; videos: number }[];
  activity: { month: string; videos: number }[];
};
export type HomeBrand = {
  advertiser: AdvertiserBrief;
  videos: number;
  channels: number;
  unknown_channel_videos: number;
};
/** 인플루언서 홈. market은 현재 공개 가능한 표본, 이전 집계 필드는 이전 클라이언트용이다. */
export type CreatorHomeData = {
  market?: HomeMarket;
  updated_at: string | null;
  window_days: number;
  feed: {
    new_24h: number;
    items: PplVideo[];
  };
  brands: {
    advertiser: AdvertiserBrief;
    videos: number;
    channels: number;
    last_checked_on: string | null;
  }[];
  new_brands: { advertiser: AdvertiserBrief; first_checked_on: string }[];
  keywords: {
    days: number;
    sample: number;
    minimum: number;
    items: { keyword: string; videos: number }[];
  };
};
export type CollaborationTerms = {
  product_name: string;
  product_url: string;
  deliverables: string;
  rights: string;
  revisions: number;
};

export type CreatorHomeFeed = Pick<CreatorHomeData, "updated_at" | "window_days"> & {
  feed: { items: PplVideo[]; new_24h?: number };
  total?: number;
  has_more?: boolean;
  /** Previous server releases returned the complete home response for either section. */
  market?: HomeMarket;
};
export type CreatorHomeInsights = Pick<
  CreatorHomeData,
  "market" | "brands" | "new_brands" | "keywords"
>;
