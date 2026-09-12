import { api } from "@/lib/api";

export type AuthStatus = "PENDING_SIGNUP" | "ACTIVE" | "SUSPENDED" | "REAUTH_REQUIRED" | "WITHDRAWAL_PENDING" | "DELETED";

export type AuthMe = {
  authenticated: boolean;
  user?: { id: string; display_name: string };
  status?: AuthStatus;
  advertiser_account?: { id: string; seed_preparation_enabled: boolean; seed_billing_enabled: boolean } | null;
  required_consents_current?: boolean;
  next_path?: string;
  account_state?: {
    withdrawal_reason: string | null;
    withdrawal_requested_at: string | null;
    withdrawal_cleanup_due_at: string | null;
    deleted_at: string | null;
  };
};

export async function getMe() { return api<AuthMe>("auth/me/"); }

export function allowedNextPath(path?: string) {
  if (!path) return "/advertiser";
  if (["/advertiser", "/advertiser/products/new", "/account"].includes(path)) return path;
  if (["/advertiser/seed", "/advertiser/seed/new", "/advertiser/seed/enrollments", "/advertiser/billing"].includes(path)) return path;
  if (/^\/advertiser\/seed\/[0-9a-f-]{36}(?:\/checkout)?$/i.test(path)) return path;
  if (/^\/advertiser\/seed\/orders\/[0-9a-f-]{36}(?:\/(?:pay|payment-return|payment-fail))?$/i.test(path)) return path;
  if (/^\/advertiser\/products\/[0-9a-f-]{36}$/i.test(path)) return path;
  return "/advertiser";
}

export function notifyLogout() {
  if (typeof BroadcastChannel !== "undefined") {
    const channel = new BroadcastChannel("porturun:auth");
    channel.postMessage("logout");
    channel.close();
  }
}
