export type Availability = "available" | "provisional" | "unavailable";

export type Metric = {
  value: string | number | null;
  source: "meta" | "porturun_meta_link" | "combined";
  availability: Availability;
  reason: string | null;
  numerator?: string | number | null;
  denominator?: number | null;
};

export type ReportSeries = {
  date: string;
  meta_spend: string | null;
  meta_link_clicks: number | null;
  tracked_visits: number | null;
  questionnaires: number | null;
  matches: number | null;
  outbound_visits: number | null;
  availability_by_source: { meta: Availability; porturun: Availability };
};

export type Insight = {
  rule_id: string;
  title: string;
  rationale: string;
  action: string;
  severity: "warning" | "attention" | "info";
  evidence: { since: string; until: string };
};

export type ExperimentReport = {
  experiment_id: number;
  experiment_name: string;
  product_id: string;
  product_name: string;
  experiment_status: string;
  meta_status: string;
  measurement_status: string;
  measurement_since: string | null;
  report_revision: string;
  period: { since: string; until: string; timezone: string; currency: string; includes_today: boolean };
  comparison: { since?: string; until?: string; available: boolean; reason: string | null; metrics?: Record<string, Metric> };
  freshness: { last_success_at: string | null; stale: boolean };
  coverage: { meta_complete_days: number; requested_days: number; internal_complete_days: number; missing_dates: string[]; provisional_dates: string[] };
  metrics: Record<string, Metric>;
  series: ReportSeries[];
  insights: Insight[];
  public_summary: string;
  manual_reference: { spend: string; reported_conversions: number; report_as_of: string | null; conversion_definition: string };
};

export type MetaAccount = { id: string; name: string; masked_external_id: string; currency: string; timezone_name: string; account_status: string; last_success_at: string | null };
export type IntegrationStatus = { configured: boolean; status: "not_connected" | "connected" | "reauth_required" | "disconnected"; can_read: boolean; can_publish: boolean; missing_permissions: string[]; last_validated_at: string | null; expires_at: string | null; ad_account: MetaAccount | null; affected_experiments: number; latest_job: { id: string; status: string } | null };
export type Campaign = { id: string; name: string; masked_external_id: string; objective: string; effective_status: string; connected_experiment_id: number | null };
export type ExperimentSummary = { id: number; name: string; status: string; status_label: string; channel: string; budget: string; starts_at: string; ends_at: string | null; public_summary: string; meta_binding: null | { id: string; campaign_name: string; measurement_status: string; tracking_url: string } };

export function kstToday() { return new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Seoul" }).format(new Date()); }
export function shiftDate(value: string, days: number) { const [year, month, day] = value.split("-").map(Number); return new Date(Date.UTC(year, month - 1, day + days)).toISOString().slice(0, 10); }
export function shortDate(value: string) { const [, month, day] = value.split("-").map(Number); return `${month}/${day}`; }
export function formatMoney(value: string | number | null) { return value === null ? "—" : `${Math.round(Number(value)).toLocaleString("ko-KR")}원`; }
export function formatCount(value: string | number | null) { return value === null ? "—" : Number(value).toLocaleString("ko-KR"); }
export function formatPercent(value: string | number | null) { return value === null ? "—" : `${Number(value).toFixed(1)}%`; }

export const reasonLabels: Record<string, string> = {
  zero_denominator: "계산할 기준 수치가 없어요.",
  not_synced: "아직 성과를 가져오지 않았어요.",
  incomplete_coverage: "일부 날짜의 데이터가 없어요.",
  field_unavailable: "Meta에서 이 항목을 제공하지 않았어요.",
  cohort_open: "집계 중 · 이동이 추가되면 달라질 수 있어요.",
  measurement_not_verified: "실험 링크 확인 후 계산할 수 있어요.",
  before_measurement_start: "측정 시작 전 날짜가 포함돼 있어요.",
  not_connected: "Meta 캠페인을 먼저 연결해주세요.",
};
