import { ApiError, message, redirectHomeIfLoginRequired, responseErrorCode, type Report } from "./creator-api";

export type Business = { logo_url?: string | null; name: string; website: string; pending_website: string; representative: string; login_email: string; contact_phone: string; contact_email: string; waitlist_requested_at: string | null; status: string; status_label: string; verified: boolean; review_note: string; needs_onboarding?: boolean };
export type ContactInfo = { email: string; email_enabled: boolean; email_verified: boolean; email_available: boolean };
export type BusinessSession = { user: { name: string } | null; analytics_id?: string | null; business: Business | null; pending_enrollment?: { email: string; email_verified: boolean } | null; csrf_token: string; oauth_configured: boolean; password_auth: boolean; email_verified: boolean; needs_password_setup: boolean; contact: ContactInfo };
export type NextAction = { label: string; actor: "business" | "creator" | "operator" | "none"; due_at: string | null; key: string };
export type ConsultationSummary = { unread: number; last_text: string; last_at: string | null; has_text_message: boolean };
export type Campaign = { id: string; title: string; desired_ppl_type: string | null; desired_ppl_type_label: string | null; brand: string; product_url: string; objective: string; audience: string; budget_min: number; budget_max: number; schedule: string; deliverables: string; rights: string; revisions: number; status: string; status_label: string; mode: string; mode_label: string; origin: string; origin_label: string; published_at: string | null; public_note: string; next_update_at: string | null; created_at: string; next_action: NextAction; consultation: ConsultationSummary | null };
export type RoomFile = { id: string; filename: string; size: number };
export type RoomMessage = { id: number; kind: "TEXT" | "SYSTEM" | "CARD"; side: string; text: string; payload: Record<string, unknown>; mine: boolean; created_at: string };
export type ReviewComment = { id: number; seconds: number | null; kind: string; text: string; side: string; resolved: boolean; created_at: string };
export type Submission = { id: number; kind: string; version: number; url: string; note: string; status: string; status_label: string; review_note: string; reviewed_at: string | null; created_at: string; comments: ReviewComment[] };
export type Brief = { id: number; version: number; key_points: string; required: string; forbidden: string; notes: string; created_by_side: string; acknowledged_at: string | null; created_at: string };
export type Publication = { url: string; video_id: string; metrics: Record<string, number>; metrics_at: string | null; published_at: string | null; checks: Record<string, boolean>; confirmed_at: string | null };
export type Settlement = { status: string; status_label: string; amount: number | null; note: string; reported_at: string | null; confirmed_at: string | null };
export type Room = { open: boolean; can_send?: boolean; send_block_reason?: string; progress: string; progress_label: string; messages: RoomMessage[]; last_id: number; last_read: number; peer_last_read: number; has_more: boolean; unread: number; actions: string[]; brief: Brief | null; briefs?: Brief[]; submissions: Submission[]; publication: Publication | null; settlement: Settlement | null };
export type RoomSummary = { open: boolean; progress: string; progress_label: string; unread: number; last_text: string; last_at: string | null; has_text_message: boolean };
export type SchedulePlan = { version: number; confirmed: boolean; business_approved: boolean; creator_approved: boolean; mine_approved: boolean; note: string; created_at: string; brief_due_at: string | null; plan_due_at: string | null; plan_review_due_at: string | null; draft_due_at: string | null; draft_review_due_at: string | null; publication_due_at: string | null; settlement_due_at: string | null };
export type Offer = { company_logo_url?: string | null; company_website?: string; channel_thumbnail?: string | null; id: string; updated_at: string; campaign: Campaign; company_name: string; company_verification: string; channel_title: string; channel_youtube_id: string | null; status: string; status_label: string; source: string; source_label: string; creator_reputation: CreatorReputation | null; proposed_fee_min: number; proposed_fee_max: number | null; creator_fee: number | null; ppl_type: string | null; ppl_type_label: string | null; idea: string; available_schedule: string; operator_note: string; business_note: string; expires_at: string; shared_fields: string[]; reports: Record<string, Report>; final_terms: string; terms_version: number; business_approved_version: number; creator_approved_version: number; contact_consent: boolean; contacts: { business: string; creator: string } | null; room: RoomSummary | null; next_action: NextAction; schedule_effective: SchedulePlan | null; schedule_pending: SchedulePlan | null };
export type MarketApplication = { offer_id: string; channel_id: string; status: string; status_label: string; expires_at: string };
export type CompanyReputation = { completed_campaigns: number; active_campaigns: number };
export type CreatorReputation = { completed_collabs: number; active_collabs: number };
export type MarketCampaign = Campaign & { company_logo_url?: string | null; contact_thread?: ContactThread | null; company_id: number; company_name: string; company_website: string; company_verification: string; company_reputation: CompanyReputation; my_application: MarketApplication | null };
export type CreatorProposal = { offer_id: string; status: string; status_label: string; source: string; expires_at: string };
export type BusinessCreator = { eligible?: boolean; listed?: boolean; contact_thread?: ContactThread | null; target_share?: number | null; target_cpv?: number | null; channel_id: string; title: string; youtube_id: string; thumbnail: string; country: string; subscriber_count: number | string | null; video_count: number | string | null; view_count: number | string | null; ppl_type: string; ppl_type_label: string; price: number | null; avg_views: number | null; cpv: number | null; reputation: CreatorReputation; my_proposal: CreatorProposal | null };
export type CreatorPrice = { ppl_type: string; ppl_type_label: string; price: number; cpv: number | null; target_cpv?: number | null };
export type BusinessCreatorDetail = { eligible?: boolean; listed?: boolean; channel_id: string; title: string; youtube_id: string; thumbnail: string; country: string; subscriber_count: number | string | null; video_count: number | string | null; view_count: number | string | null; avg_views: number | null; prices: CreatorPrice[]; reputation: CreatorReputation; my_proposal: CreatorProposal | null };
export type CreatorChannel = BusinessCreatorDetail & { avg_views_at: string | null; target_share?: number | null; target_cpv?: number | null; primary_ppl_type?: string | null; reports?: Record<string, Report>; videos?: { title: string; youtube_id: string; view_count: number | string | null; published_at: string | null }[] };
export type DirectoryOpenCampaign = { id: string; title: string; budget_min: number; budget_max: number };
export type DirectoryPitch = { offer_id: string; channel_id: string; status: string; status_label: string; expires_at: string };
export type DirectoryCompany = { logo_url?: string | null; contact_thread?: ContactThread | null; id: number; name: string; website: string; verification: string; reputation: CompanyReputation; budget_min: number | null; budget_max: number | null; open_campaigns: DirectoryOpenCampaign[]; my_pitch: DirectoryPitch | null };
export type CompanyListItem = Omit<DirectoryCompany, "open_campaigns"> & { eligible?: boolean; open_campaign_count: number; matching_campaign_count: number; open_campaigns: MarketCampaign[] };
export type AdvertisingEvidence = { source: string; source_label: string; url: string; checked_on: string };
export type ExternalCompany = { id: string; name: string; website: string; description: string; logo_url: string | null; last_checked_on: string | null; evidence: AdvertisingEvidence[] };
export type CompanyDirectoryItem = { kind: "registered"; company: CompanyListItem } | { kind: "external"; company: ExternalCompany };
export type DiscoverItem = { kind: "campaign"; campaign: MarketCampaign } | { kind: "company"; company: DirectoryCompany };
export type Consultation = { messages: RoomMessage[]; has_more: boolean; last_id: number; last_read: number; open: boolean };
export type MatchingNotification = { id: number; text: string; target: string; read_at: string | null; created_at: string };
export type NotificationPage = { notifications: MatchingNotification[]; has_more: boolean; unread_count: number };
export type SafetyReport = { id: number; reason: string; reason_label: string; status: string; status_label: string; offer_id: string | null; campaign_id: string | null; created_at: string };
export type Collaboration = { available: boolean; eligible: boolean; registered: boolean; listed: boolean; prices: Record<string, number>; analytics_enabled: boolean; analytics_consented: boolean };

export async function matchingApi<T>(path: string, csrf?: string, data?: unknown, signal?: AbortSignal): Promise<T> {
  const form = data instanceof FormData;
  const response = await fetch(`/api/${path}`, {
    method: csrf ? "POST" : "GET", credentials: "same-origin", cache: "no-store", signal,
    headers: csrf ? { "X-CSRFToken": csrf, ...(form ? {} : { "Content-Type": "application/json" }) } : undefined,
    body: csrf ? (form ? data : JSON.stringify(data || {})) : undefined,
  });
  const payload: unknown = await response.json().catch(() => null);
  if (!response.ok || !payload || typeof payload !== "object") {
    const code = responseErrorCode(payload);
    redirectHomeIfLoginRequired(code);
    if (payload === null) throw new ApiError(code, "서비스에 연결하지 못했습니다. 잠시 후 다시 시도해 주세요.");
    const detail = (payload as { detail?: unknown }).detail;
    throw new ApiError(code, typeof detail === "string" && detail ? detail : message(code), (payload as { field_errors?: unknown }).field_errors);
  }
  return payload as T;
}

export type ContactThread = { kind: "offer" | "inquiry"; id: string };
export type DiscoveryTarget = { channel_id: string; campaign_id?: string | null; company_id?: number; ppl_type?: string | null };
export type InquiryContext = DiscoveryTarget & { company_logo_url?: string | null; channel_thumbnail?: string | null; company_id: number; company_name: string; company_website: string; channel_title: string; channel_youtube_id: string; campaign_title: string | null; ppl_type_label: string | null; reference_price: number | null };
export type Inquiry = InquiryContext & { id: string; status: "OPEN" | "CLOSED" | "LINKED"; open: boolean; replied: boolean; expires_at: string; updated_at: string; thread: ContactThread; room: { unread: number; last_text: string; last_at: string | null } };
export type InquiryRoom = Pick<Room, "open" | "can_send" | "send_block_reason" | "messages" | "last_id" | "last_read" | "peer_last_read" | "has_more" | "unread">;
