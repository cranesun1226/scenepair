"use client";

import { AlertCircle, CheckCircle2, Clock3, LoaderCircle, RefreshCw } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";

import { confirmSeedPayment, getSeedOrder, refreshSeedPayment, type SeedOrder } from "@/lib/billing";
import { ApiError } from "@/lib/api";

const pendingStatuses = new Set(["confirming", "payment_unknown", "cancelling", "refund_pending"]);

export function PaymentReturn({ orderId }: { orderId: string }) {
  const router = useRouter();
  const params = useSearchParams();
  const started = useRef(Date.now());
  const submitted = useRef(false);
  const authentication = useRef<{ paymentKey: string; providerOrderId: string; amount: number } | null>(null);
  const [retrying, setRetrying] = useState(false);
  const [order, setOrder] = useState<SeedOrder | null>(null);
  const [error, setError] = useState("");
  const [stopped, setStopped] = useState(false);

  const load = useCallback(async () => {
    try {
      const latest = await getSeedOrder(orderId);
      setOrder(latest);
      return latest;
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) {
        router.replace(`/login?return_to=${encodeURIComponent(`/advertiser/seed/orders/${orderId}`)}`);
        return null;
      }
      setError(caught instanceof Error ? caught.message : "결제 결과를 확인하지 못했어요.");
      return null;
    }
  }, [orderId, router]);

  useEffect(() => {
    if (submitted.current) return;
    submitted.current = true;
    const paymentKey = params.get("paymentKey");
    const providerOrderId = params.get("orderId");
    const amount = Number(params.get("amount"));
    if (paymentKey && providerOrderId && Number.isSafeInteger(amount) && amount > 0) {
      authentication.current = { paymentKey, providerOrderId, amount };
    }
    window.history.replaceState(window.history.state, "", `/advertiser/seed/orders/${orderId}/payment-return`);
    async function confirm() {
      const current = await load();
      if (!current || current.status !== "awaiting_payment") return;
      if (!authentication.current) {
        setError("결제 인증 정보가 없어 주문 상태를 서버에서 다시 확인해야 해요.");
        return;
      }
      try {
        const result = await confirmSeedPayment(current, authentication.current.paymentKey, authentication.current.providerOrderId, authentication.current.amount);
        setOrder(result.order);
      } catch (caught) {
        if (caught instanceof ApiError && caught.code === "VERSION_CONFLICT") await load();
        else setError(caught instanceof Error ? caught.message : "결제 확인 요청을 저장하지 못했어요.");
      }
    }
    void confirm();
  }, [load, orderId, params]);

  useEffect(() => {
    if (!order || !pendingStatuses.has(order.status) || stopped) return;
    const elapsed = Date.now() - started.current;
    if (elapsed >= 120_000) { setStopped(true); return; }
    const timer = window.setTimeout(() => void load(), elapsed < 30_000 ? 2_000 : 5_000);
    return () => window.clearTimeout(timer);
  }, [load, order, stopped]);

  async function refresh() {
    if (retrying) return;
    setRetrying(true); setError("");
    setStopped(false); started.current = Date.now();
    try {
      const current = await load();
      if (!current) return;
      const auth = authentication.current;
      if (current.status === "awaiting_payment" && auth) {
        const result = await confirmSeedPayment(current, auth.paymentKey, auth.providerOrderId, auth.amount);
        setOrder(result.order);
      } else if (current.allowed_actions.includes("refresh_payment")) {
        await refreshSeedPayment(current);
        await load();
      }
    } catch (caught) {
      if (caught instanceof ApiError && caught.code === "VERSION_CONFLICT") await load();
      else if (!(caught instanceof ApiError && ["REQUEST_IN_PROGRESS", "RATE_LIMITED"].includes(caught.code))) setError(caught instanceof Error ? caught.message : "상태 확인을 요청하지 못했어요.");
    } finally { setRetrying(false); }
  }

  const needsConfirmation = order?.status === "awaiting_payment";
  const success = order?.status === "queued";
  const refunded = order?.status === "refunded";
  const terminalError = order && ["payment_failed", "cancelled", "expired", "manual_review"].includes(order.status);
  return <section className="payment-result" aria-live="polite">
    {success ? <CheckCircle2 className="success" /> : refunded ? <CheckCircle2 /> : terminalError || needsConfirmation || error ? <AlertCircle /> : <LoaderCircle className="spin" />}
    <span>테스트 결제 · 실제 청구 없음</span>
    <h1>{success ? "테스트 참가 접수가 완료됐어요" : refunded ? "테스트 결제 환급이 완료됐어요" : terminalError ? order.status_label : needsConfirmation || error ? "결제 확인이 아직 끝나지 않았어요" : "결제 결과를 확인하고 있어요"}</h1>
    <p>{success ? "소재별 광고비 예약이 확인되어 최대 7일의 테스트 참가 대기가 시작됐습니다. 광고는 집행되지 않습니다." : refunded ? "원결제 테스트 취소와 광고비 원장 반영을 모두 확인했습니다." : terminalError ? "새 결제를 시작하지 말고 주문 상세의 현재 상태와 안내를 확인해주세요." : needsConfirmation || error ? "아래에서 상태를 다시 확인해주세요. 새로운 주문을 만들 필요는 없습니다." : "다시 결제하지 않아도 됩니다. 페이지를 닫아도 서버에서 같은 주문을 계속 확인합니다."}</p>
    {error && <p className="error" role="alert">{error}</p>}
    <div>{order && <Link className="button" href={`/advertiser/seed/orders/${order.id}`}>주문 상세 보기</Link>}{!success && !refunded && !terminalError && <button className="button secondary" onClick={() => void refresh()} disabled={retrying}><RefreshCw /> 상태 다시 확인</button>}<Link className="text-link" href="/advertiser/seed/enrollments"><Clock3 /> 나중에 확인</Link></div>
  </section>;
}
