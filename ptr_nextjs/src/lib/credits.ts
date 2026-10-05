import { matchingApi } from "./matching-api";

export type CreditOrder = {
  receipt_url?: string;
  purchase_version?: string;
  id: string;
  quantity: number;
  amount: number;
  status: string;
  remaining: number;
  reserved: number;
  refunded_amount: number;
  created_at: string;
};
export type CreditWallet = {
  next_offset: number | null;
  balance: number;
  reserved: number;
  review_required: boolean;
  enabled: boolean;
  writes_enabled: boolean;
  payment_mode: string;
  client_key: string | null;
  customer_key: string;
  orders: CreditOrder[];
  refunds: { id: string; quantity: number; amount: number; status: string; created_at: string }[];
  entries: {
    id: string;
    kind: string;
    delta: number;
    reserved_delta: number;
    balance_after: number;
    created_at: string;
  }[];
};
export type UnlockQuote = {
  id: string;
  expires_at: string;
  required_credits: number;
  unlock_amount: number;
  advertising_total: number;
  excluded_count: number;
  channels: {
    channel_id: string;
    title: string;
    ppl_type: string | null;
    price: number;
    eligible: boolean;
    reason: string | null;
    charged: boolean;
  }[];
};
export type QuoteSelection = {
  mode: "single" | "selected" | "top10" | "top100" | "all";
  channel_ids?: string[];
  filters: Record<string, string[]>;
};
export const walletApi = (offset = 0, signal?: AbortSignal) =>
  matchingApi<CreditWallet>(
    `business/credits/wallet/?offset=${offset}`,
    undefined,
    undefined,
    signal,
  );
export const quoteApi = (csrf: string, selection: QuoteSelection) =>
  matchingApi<{ quote: UnlockQuote }>("business/credits/unlock-quotes/", csrf, {
    ...selection,
    client_key: crypto.randomUUID(),
  });

type RenderedWidget = { destroy(): void };
export type PaymentMethodWidget = RenderedWidget & {
  getSelectedPaymentMethod(): Promise<{ code: string }>;
};
export type PaymentWidgets = {
  setAmount(amount: { currency: "KRW"; value: number }): Promise<void>;
  renderPaymentMethods(options: {
    selector: string;
    variantKey: string;
  }): Promise<PaymentMethodWidget>;
  renderAgreement(options: { selector: string; variantKey: string }): Promise<RenderedWidget>;
  requestPayment(options: {
    orderId: string;
    orderName: string;
    successUrl: string;
    failUrl: string;
    windowTarget: "self";
  }): Promise<void>;
};
declare global {
  interface Window {
    TossPayments?: (key: string) => { widgets(options: { customerKey: string }): PaymentWidgets };
  }
}
let sdk: Promise<void> | undefined;
export function loadToss(): Promise<void> {
  if (window.TossPayments) return Promise.resolve();
  if (!sdk)
    sdk = new Promise<void>((resolve, reject) => {
      const script = document.createElement("script");
      script.src = "https://js.tosspayments.com/v2/standard";
      script.onload = () => resolve();
      script.onerror = () => {
        sdk = undefined;
        script.remove();
        reject(new Error("결제창에 연결하지 못했습니다."));
      };
      document.head.append(script);
    });
  return sdk;
}
