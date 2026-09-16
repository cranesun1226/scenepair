import { message, type Report } from "./creator-api";

export type Business = { name: string; website: string; representative: string; login_email: string; corporate_email: string; status: string; status_label: string; verified: boolean; review_note: string; documents: { id: string; filename: string; uploaded_at: string }[] };
export type ContactInfo = { email: string; email_enabled: boolean; email_verified: boolean; email_available: boolean };
export type BusinessSession = { user: { name: string } | null; business: Business | null; csrf_token: string; oauth_configured: boolean; contact: ContactInfo };
export type Campaign = { id: string; title: string; brand: string; product_url: string; category: string; objective: string; audience: string; budget_min: number; budget_max: number; format: string; schedule: string; deliverables: string; rights: string; revisions: number; status: string; status_label: string; public_note: string; next_update_at: string | null; created_at: string };
export type Offer = { id: string; updated_at: string; campaign: Campaign; company_name: string; company_verification: string; channel_title: string; channel_youtube_id: string | null; status: string; status_label: string; proposed_fee: number; creator_fee: number | null; idea: string; available_schedule: string; operator_note: string; expires_at: string; shared_fields: string[]; reports: Record<string, Report>; final_terms: string; terms_version: number; business_approved_version: number; creator_approved_version: number; contact_consent: boolean; contacts: { business: string; creator: string } | null; discussion: { id: number; side: string; text: string; created_at: string }[] };
export type MatchingNotification = { id: number; text: string; target: string; read_at: string | null; created_at: string };
export type Collaboration = { available: boolean; categories: string; excluded_categories: string; minimum_fee: number; maximum_fee: number | null; formats: string; availability: string; notes: string };

export async function matchingApi<T>(path: string, csrf?: string, data?: unknown, signal?: AbortSignal): Promise<T> {
  const form = data instanceof FormData;
  const response = await fetch(`/api/${path}`, {
    method: csrf ? "POST" : "GET", credentials: "same-origin", cache: "no-store", signal,
    headers: csrf ? { "X-CSRFToken": csrf, ...(form ? {} : { "Content-Type": "application/json" }) } : undefined,
    body: csrf ? (form ? data : JSON.stringify(data || {})) : undefined,
  });
  const payload = await response.json().catch(() => { throw new Error("서비스에 연결하지 못했습니다. 잠시 후 다시 시도해 주세요."); });
  if (!response.ok) throw new Error(payload.detail || message(payload.error));
  return payload as T;
}
