import { api } from "@/lib/api";
import { idempotentSeedRequest } from "@/lib/seed";

export const ENROLLMENT_NOTICE_VERSION = "seed-enrollment-test-2026-09.v1";

export type BillingConfig = {
  mode: "disabled" | "test";
  provider: "fake" | "toss";
  enabled: boolean;
  client_key: string;
  variant_key: string;
  customer_key: string;
  methods: string[];
  notice_version: string;
};

export type EnrollmentQuote = {
  quote_id: string;
  hash: string;
  expires_at: string;
  preparation_version: number;
  snapshot: {
    product: { name: string; provider_name: string; url: string };
    cohort: { id: string; version: number; name: string };
    item_count: number;
    unit_amount: number;
    total_amount: number;
    service_fee: number;
    waiting_limit_seconds: number;
    items: Array<{
      slot: number;
      revision_id: string;
      asset_id: string;
      amount: number;
      payload: { copy?: { headline?: string; primary_text?: string }; destination?: { url?: string } };
    }>;
  };
};

export type SeedOrder = {
  id: string;
  version: number;
  status: string;
  status_label: string;
  product_name: string;
  item_count: number;
  mode: "test";
  preparation_id: string;
  contract_id: string;
  contract_hash: string;
  currency: "KRW";
  total_amount: number;
  reserved_amount: number;
  refund_pending_amount: number;
  refunded_amount: number;
  spent_amount: 0;
  created_at: string;
  expires_at: string;
  success_url: string;
  fail_url: string;
  queued_at: string | null;
  waiting_expires_at: string | null;
  payment: { status: string; provider: "fake" | "toss"; provider_order_id: string; last_checked_at: string | null };
  enrollments: Array<{ id: string; slot: number; amount: number; status: string; asset_url: string }>;
  allowed_actions: string[];
  contract?: null | { snapshot: EnrollmentQuote["snapshot"] & { confirmations: Record<string, boolean> }; notice_version: string; accepted_at: string };
  refund?: null | { status: string; requested_amount: number; settled_amount: number };
  events?: Array<{ type: string; reason_code: string; summary: Record<string, unknown>; occurred_at: string }>;
};

export type BillingBalance = {
  mode: "test";
  currency: "KRW";
  available: number;
  reserved: number;
  refund_pending: number;
  total_paid: number;
  total_refunded: number;
  as_of: string;
};

export type BillingTransaction = {
  id: string;
  type: "capture" | "reserve" | "release" | "refund_hold" | "refund_settle";
  order_id: string;
  enrollment_ids: string[];
  amount: number;
  occurred_at: string;
};

export function formatWon(value: number) {
  return `${value.toLocaleString("ko-KR")}원`;
}

export function getBillingConfig() {
  return api<BillingConfig>("billing/config/");
}

export function createEnrollmentQuote(preparationId: string, batchId: string) {
  return idempotentSeedRequest<EnrollmentQuote>("seed-enrollment-quotes/", {
    method: "POST",
    body: { preparation_id: preparationId, batch_id: batchId },
  });
}

export function createSeedOrder(quote: EnrollmentQuote, confirmations: Record<string, boolean>) {
  return idempotentSeedRequest<SeedOrder>("seed-orders/", {
    method: "POST",
    body: {
      quote_id: quote.quote_id,
      quote_hash: quote.hash,
      preparation_version: quote.preparation_version,
      notice_version: ENROLLMENT_NOTICE_VERSION,
      confirmations,
    },
  });
}

export function getSeedOrder(orderId: string) {
  return api<SeedOrder>(`seed-orders/${orderId}/`);
}

export function getSeedOrders(status?: string, cursor?: string) {
  const params = new URLSearchParams();
  if (status) params.set("status", status);
  if (cursor) params.set("cursor", cursor);
  const query = params.size ? `?${params}` : "";
  return api<{ items: SeedOrder[]; next_cursor: string | null }>(`seed-orders/${query}`);
}

export function confirmSeedPayment(order: SeedOrder, paymentKey: string, providerOrderId: string, amount: number) {
  return idempotentSeedRequest<{ operation_id: string; order: SeedOrder }>(`seed-orders/${order.id}/confirm/`, {
    method: "POST",
    version: order.version,
    body: { payment_key: paymentKey, provider_order_id: providerOrderId, amount },
  });
}

export function refreshSeedPayment(order: SeedOrder) {
  return idempotentSeedRequest<{ operation_id: string }>(`seed-orders/${order.id}/refresh-payment/`, {
    method: "POST",
    version: order.version,
    body: {},
  });
}

export function cancelSeedOrder(order: SeedOrder, note = "") {
  return idempotentSeedRequest<SeedOrder>(`seed-orders/${order.id}/cancel/`, {
    method: "POST",
    version: order.version,
    body: { confirm_whole_order: true, reason: "user_cancelled", note },
  });
}

export function getBillingBalance() {
  return api<BillingBalance>("billing/balance/");
}

export function getBillingTransactions(cursor?: string) {
  const query = cursor ? `?cursor=${encodeURIComponent(cursor)}` : "";
  return api<{ items: BillingTransaction[]; next_cursor: string | null }>(`billing/transactions/${query}`);
}
