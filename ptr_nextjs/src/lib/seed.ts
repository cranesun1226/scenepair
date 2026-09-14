import { api, ApiError, type ApiMethod } from "@/lib/api";

export type SeedStatus = "draft" | "analyzing" | "input_required" | "product_review_pending" | "product_changes_requested" | "rejected" | "creative_editing" | "generating" | "creative_review_pending" | "prepared" | "archived" | "trashed";

export type SeedManualInput = {
  product_name?: string;
  provider_name?: string;
  description?: string;
  target_audience?: string;
  price_text?: string;
  benefits?: string[];
  desired_direction?: string;
};

export type SeedRun = {
  id: string; kind: string; status: string; stage: string;
  missing_fields: Array<{ field?: string; reason?: string; question?: string }>;
  warnings: Array<{ code?: string; message?: string }>;
  error_code: string; ready_count: number; started_at: string | null;
  completed_at: string | null; next_poll_after_ms: number | null;
};

export type SeedRevision = {
  id: string; number: number; input_version: number; status: string; content_hash: string;
  payload: {
    concept_title?: string; key_message?: string;
    copy?: { primary_text?: string; headline?: string; description?: string; cta?: string };
    image_copy?: { headline?: string; supporting?: string; badge?: string | null; cta_label?: string };
    strategy?: { audience?: string; benefit?: string };
    review_items?: string[];
  };
  validation: Record<string, unknown>;
  final_asset: null | { id: string; sha256: string; width: number; height: number; status: string; content_url: string };
};

export type SeedDraft = {
  id: string; slot: number; current_revision: SeedRevision | null;
  selectable: boolean; unselectable_reason: string | null;
  assessment: null | { id: string; outcome: "pass" | "review_required" | "input_required" | "block" | "retryable_failure"; reason_codes: string[] };
};

export type SeedPreparation = {
  id: string; product_id: string; project_id: string; status: SeedStatus; status_label: string;
  lock_version: number; input_version: number;
  workflow_version: 1 | 2;
  automation_state: "idle" | "running" | "paused" | "finished";
  pause_reason: string;
  migration_state: "ready" | "copying" | "failed" | "deferred";
  origin: "native" | "legacy_import";
  product_input: { url: string; manual_input: SeedManualInput; rights_attested_at: string | null; rights_notice_version: string };
  resolved_product: null | { name: string; provider_name: string; url: string; description: string; target_audience: string; benefits: string[]; price_text: string };
  analysis: null | {
    identity?: { source_ids?: string[] };
    claims?: Array<{ id: string; kind: string; value: string; verification: string; evidence_text: string; source_ids: string[] }>;
    competitive_profile?: { target_customer: string; problem: string; purchase_context: string; conversion_difficulty: string };
    warnings?: Array<{ code: string; message: string }>;
    policy_flags?: Array<{ code: string; severity: string; reason: string }>;
  };
  analysis_sources: Array<{ id: string; kind: string; title: string; url: string; status: string }>;
  current_run: SeedRun | null;
  cohort: null | { id: string; version: number; name: string; target_customer: string; problem: string; purchase_context: string; conversion_difficulty: string };
  cohort_needs_review: boolean;
  drafts: SeedDraft[];
  active_batch: null | { id: string; snapshot_hash: string; approved_at: string; items: Array<{ slot: number; revision_id: string; payload: SeedRevision["payload"]; asset_id: string; destination_url: string; content_url: string }>; budget_notice: { unit_amount: number; selected_count: number; total_amount: number; charged_amount: number } };
  current_product_review: null | { id: string; kind: "product"; status: string };
  current_product_assessment: null | { id: string; outcome: "pass" | "review_required" | "input_required" | "block" | "retryable_failure"; reason_codes: string[]; requested_fields: string[]; policy_version: string };
  current_review: null | { id: string; kind: "product" | "creative"; status: string; requested_at: string; decided_at: string | null; public_reason: string; requested_fields: string[]; problem_revision_ids: string[]; return_to: string };
  public_history: Array<{ id: string; event_type: string; occurred_at: string; public_reason: string }>;
  approval_readiness: { eligible_revision_ids: string[]; review_required_revision_ids: string[]; blocked_revision_ids: string[] };
  capabilities: { can_save: boolean; can_start_ai: boolean; can_checkout: boolean };
  trashed_at: string | null; purge_after: string | null; content_purged_at: string | null;
  allowed_actions: string[]; updated_at: string; prepared_at: string | null; archived_at: string | null;
  can_enroll: boolean; enrollment_block_reason: string;
};

export type SeedListItem = {
  id: string; kind: "preparation" | "legacy_product" | "legacy_project"; product_name: string; domain: string;
  status: SeedStatus | "migration_pending"; status_label: string;
  cohort_name?: string | null; ready_count?: number; selected_count?: number; updated_at: string; next_action: string | null;
  migration_state?: "pending" | "ready" | "copying" | "failed" | "deferred";
  canonical_preparation_id?: string | null;
  thumbnail_url?: string | null;
  lock_version?: number; allowed_actions?: string[]; purge_after?: string | null;
  active_order?: null | { id: string; status: string; status_label: string };
};

export type SeedEnvelope = { preparation: SeedPreparation; run: SeedRun | null; batch_id?: string };
export type SeedWorkFilter = "all" | "mine" | "ai" | "review" | "prepared" | "archived" | "trashed";
export type SeedList = { items: SeedListItem[]; next_cursor: string | null; active_count: number; creation_limit: number; counts: Record<SeedWorkFilter, number> };

type SeedRequestOptions = {
  method: Exclude<ApiMethod, "GET">;
  body: unknown;
  version?: number;
  timeout?: number;
};

const retryKeys = new Map<string, string>();

export function createSeedRequestKey() {
  return crypto.randomUUID();
}

export function seedHeaders(requestKey: string, version?: number) {
  return {
    "Idempotency-Key": requestKey,
    ...(version === undefined ? {} : { "If-Match": `"${version}"` }),
  };
}

export async function idempotentSeedRequest<T>(path: string, options: SeedRequestOptions) {
  const signature = JSON.stringify([
    options.method,
    path,
    options.version ?? null,
    options.body,
  ]);
  const requestKey = retryKeys.get(signature) ?? createSeedRequestKey();
  retryKeys.set(signature, requestKey);
  try {
    const result = await api<T>(path, {
      method: options.method,
      headers: seedHeaders(requestKey, options.version),
      body: options.body,
      timeout: options.timeout,
    });
    retryKeys.delete(signature);
    return result;
  } catch (error) {
    if (!(error instanceof ApiError) || error.status !== 0) retryKeys.delete(signature);
    throw error;
  }
}

export async function getSeedPreparation(id: string) {
  return api<SeedEnvelope>(`advertiser/seed-preparations/${id}/`);
}

export async function getSeedWorkItems(filter: SeedWorkFilter, cursor?: string) {
  const params = new URLSearchParams({ filter });
  if (cursor) params.set("cursor", cursor);
  return api<SeedList>(`advertiser/work-items/?${params}`);
}

export async function mutateSeed(id: string, action: string, version: number, body: unknown) {
  return idempotentSeedRequest<SeedEnvelope>(`advertiser/seed-preparations/${id}/${action}/`, {
    method: "POST", version, body, timeout: 30_000,
  });
}

export const SEED_RIGHTS_NOTICE = "creative-assets-2026-09.v1";
export const SEED_APPROVAL_NOTICE_V1 = "seed-preparation-2026-09.v1";
export const SEED_APPROVAL_NOTICE = "seed-preparation-2026-09.v2";
