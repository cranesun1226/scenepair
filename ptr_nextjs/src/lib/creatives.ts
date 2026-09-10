import { api } from "@/lib/api";

export type CreativeAsset = {
  id: string;
  kind: string;
  sha256: string;
  mime_type: string;
  width: number | null;
  height: number | null;
  status: string;
  content_url: string;
};

export type CreativeRevision = {
  id: string;
  number: number;
  input_version: number;
  payload: {
    copy?: { primary_text?: string; headline?: string; description?: string; cta?: string };
    image_copy?: { headline?: string; supporting?: string; badge?: string; cta_label?: string };
    strategy?: { angle?: string; audience?: string };
  };
  status: string;
  content_hash: string;
  validation: Record<string, unknown>;
  final_asset: CreativeAsset | null;
  created_at: string;
};

export type CreativeDraft = {
  id: string;
  slot: number;
  concept_type: string;
  current_revision: CreativeRevision | null;
};

export type CreativeRun = {
  id: string;
  sequence: number;
  kind: string;
  status: "queued" | "running" | "retry" | "needs_input" | "ready" | "partial" | "failed" | "cancelled";
  stage: string;
  missing_fields: string[];
  warnings: string[];
  error_code: string;
  ready_count: number;
  next_poll_after_ms: number | null;
};

export type CreativeApproval = {
  id: string;
  revision_id: string;
  snapshot_hash: string;
  approved_at: string;
  expires_at: string;
  revoked_at: string | null;
};

export type CreativeRegistration = {
  id: string;
  approval_id: string;
  channel: "manual" | "meta_api";
  destination_mode: string;
  destination_url: string;
  snapshot_hash: string;
  snapshot: Record<string, unknown>;
  status: string;
  publish_step: string;
  external_objects: Record<string, string>;
  error_code: string;
  created_at: string;
  updated_at: string;
};

export type CreativeProject = {
  id: string;
  product_id: string | null;
  source_url: string;
  title: string;
  input_mode: string;
  manual_input: Record<string, unknown>;
  destination_config: Record<string, unknown>;
  input_version: number;
  lock_version: number;
  status: string;
  updated_at: string;
  current_run: CreativeRun | null;
  drafts?: CreativeDraft[];
  latest_approval?: CreativeApproval | null;
  registration?: CreativeRegistration | null;
};

export function requestKey() {
  return crypto.randomUUID();
}

export function mutationHeaders(key = requestKey(), lockVersion?: number) {
  return {
    "Idempotency-Key": key,
    ...(lockVersion === undefined ? {} : { "If-Match": `\"${lockVersion}\"` }),
  };
}

export function getCreativeProject(projectId: string) {
  return api<CreativeProject>(`advertiser/creative-projects/${encodeURIComponent(projectId)}/`);
}

export function creativeStatusLabel(status?: string) {
  return ({
    queued: "생성 대기",
    running: "생성 중",
    retry: "재시도 중",
    needs_input: "추가 정보 필요",
    ready: "초안 준비 완료",
    partial: "일부 초안 완료",
    failed: "생성 실패",
    cancelled: "생성 취소",
    prepared: "등록 준비 완료",
    registered: "Meta 등록 완료",
    unknown: "등록 상태 확인 필요",
  } as Record<string, string>)[status ?? ""] ?? status ?? "준비 중";
}
