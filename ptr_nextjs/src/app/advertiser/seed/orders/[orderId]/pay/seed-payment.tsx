"use client";

import type { TossPaymentsWidgets } from "@tosspayments/tosspayments-sdk";
import { AlertCircle, ArrowLeft, CreditCard, FlaskConical, LoaderCircle, RefreshCw, ShieldCheck } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";

import { formatWon, getBillingConfig, getSeedOrder, type BillingConfig, type SeedOrder } from "@/lib/billing";
import { ApiError } from "@/lib/api";

export function SeedPayment({ orderId }: { orderId: string }) {
  const router = useRouter();
  const payLock = useRef(false);
  const [pgAgreement, setPgAgreement] = useState(false);
  const widgetsRef = useRef<TossPaymentsWidgets | null>(null);
  const [order, setOrder] = useState<SeedOrder | null>(null);
  const [config, setConfig] = useState<BillingConfig | null>(null);
  const [sdkReady, setSdkReady] = useState(false);
  const [agreement, setAgreement] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    setError("");
    try {
      const [nextOrder, nextConfig] = await Promise.all([getSeedOrder(orderId), getBillingConfig()]);
      setOrder(nextOrder); setConfig(nextConfig);
      if (nextOrder.status !== "awaiting_payment") router.replace(`/advertiser/seed/orders/${orderId}`);
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) {
        router.replace(`/login?return_to=${encodeURIComponent(`/advertiser/seed/orders/${orderId}/pay`)}`);
        return;
      }
      setError(caught instanceof Error ? caught.message : "주문을 불러오지 못했어요.");
    }
  }, [orderId, router]);

  useEffect(() => { void load(); }, [load]);
  useEffect(() => {
    setSdkReady(false);
    setPgAgreement(false);
    if (!order || !config?.enabled || order.status !== "awaiting_payment") return;
    if (config.provider === "fake") { setSdkReady(true); setPgAgreement(true); return; }
    let active = true;
    let methods: Awaited<ReturnType<TossPaymentsWidgets["renderPaymentMethods"]>> | undefined;
    let terms: Awaited<ReturnType<TossPaymentsWidgets["renderAgreement"]>> | undefined;
    const cleanup = () => { void methods?.destroy(); void terms?.destroy(); };
    async function initialize() {
      try {
        const { loadTossPayments } = await import("@tosspayments/tosspayments-sdk");
        if (!active) return;
        const toss = await loadTossPayments(config!.client_key);
        if (!active) return;
        const widgets = toss.widgets({ customerKey: config!.customer_key });
        await widgets.setAmount({ currency: "KRW", value: order!.total_amount });
        if (!active) return;
        methods = await widgets.renderPaymentMethods({ selector: "#toss-payment-methods", variantKey: config!.variant_key || undefined });
        if (!active) { cleanup(); return; }
        terms = await widgets.renderAgreement({ selector: "#toss-agreement" });
        if (!active) { cleanup(); return; }
        terms.on("agreementStatusChange", state => { if (active) setPgAgreement(state.agreedRequiredTerms); });
        widgetsRef.current = widgets;
        setSdkReady(true);
      } catch {
        if (active) setError("결제 화면을 불러오지 못했어요. 주문은 그대로 유지됩니다.");
      }
    }
    void initialize();
    return () => { active = false; widgetsRef.current = null; cleanup(); };
  }, [config, order]);

  async function pay() {
    if (!order || !config?.enabled || !agreement || !pgAgreement || !sdkReady || payLock.current) return;
    payLock.current = true;
    setBusy(true); setError("");
    const successUrl = order.success_url;
    const failUrl = order.fail_url;
    try {
      const latest = await getSeedOrder(order.id);
      if (latest.status !== "awaiting_payment") {
        router.replace(`/advertiser/seed/orders/${order.id}`);
        return;
      }
      if (new Date(latest.expires_at).getTime() <= Date.now()) {
        throw new Error("주문 결제 기한이 지났어요. 주문 상세에서 새 참가 신청을 시작해주세요.");
      }
      if (config.provider === "fake") {
        const paymentKey = `fake_done_${crypto.randomUUID()}`;
        router.push(`${successUrl}?paymentKey=${encodeURIComponent(paymentKey)}&orderId=${encodeURIComponent(order.payment.provider_order_id)}&amount=${order.total_amount}`);
        return;
      }
      await widgetsRef.current?.requestPayment({
        orderId: order.payment.provider_order_id,
        orderName: `${order.contract?.snapshot.product.name ?? "Seed 테스트 참가"} 소재 ${order.contract?.snapshot.item_count ?? 1}개`,
        successUrl,
        failUrl,
      });
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "결제 요청을 시작하지 못했어요. 주문 상세에서 현재 상태를 확인해주세요.");
    } finally {
      payLock.current = false;
      setBusy(false);
    }
  }

  if (!order || !config) return <>{error ? <section className="billing-load-error" role="alert"><AlertCircle /><h1>주문을 불러오지 못했어요</h1><p>{error}</p><button className="button secondary" onClick={() => void load()}><RefreshCw /> 다시 시도</button></section> : <div className="billing-loading" role="status"><LoaderCircle className="spin" /> 안전한 테스트 주문서를 준비하고 있어요…</div>}</>;
  return <>
    <Link className="seed-back" href={`/advertiser/seed/orders/${order.id}`}><ArrowLeft /> 주문 상세</Link>
    <header className="billing-heading compact"><span><CreditCard /> TEST PAYMENT</span><h1>{formatWon(order.total_amount)} 테스트 결제</h1><p>승인 소재 {order.contract?.snapshot.item_count ?? 0}개의 참가 광고비를 테스트로 확인합니다.</p></header>
    <div className="test-payment-banner"><FlaskConical /><div><strong>테스트 결제 · 실제 청구 없음</strong><p>실제 카드번호를 포투런이 직접 받지 않으며, 테스트 상점의 결제 화면만 사용합니다.</p></div></div>
    {!config.enabled && <section className="billing-load-error"><ShieldCheck /><h2>새 테스트 결제가 비활성화되어 있어요</h2><p>주문은 보존됩니다. 운영 설정이 열린 뒤 같은 주문에서 다시 확인해주세요.</p></section>}
    {config.enabled && <div className="payment-layout"><section className="billing-card payment-provider"><div className="billing-section-heading"><span>01</span><div><h2>테스트 카드 선택</h2><p>카드 결제만 지원하며 결제수단과 필수 PG 약관은 아래에서 확인합니다.</p></div></div>{config.provider === "fake" ? <div className="fake-payment"><strong>개발용 결제 모의 화면</strong><p>실제 결제 없이 참가 신청과 취소를 체험할 수 있어요.</p><div><CreditCard /><span>테스트 카드<small>실제 카드 정보 입력 없음</small></span><strong>{formatWon(order.total_amount)}</strong></div></div> : <><div id="toss-payment-methods" className="toss-frame" aria-label="토스페이먼츠 결제수단" /><div id="toss-agreement" className="toss-frame" aria-label="토스페이먼츠 필수 약관" /></>}{error && <p className="error" role="alert">{error}</p>}{!sdkReady && !error && <p className="loading-message"><LoaderCircle className="spin" /> 결제 화면을 불러오는 중…</p>}{error && <button className="button secondary" type="button" onClick={() => window.location.reload()}><RefreshCw /> 결제 화면 다시 불러오기</button>}</section><aside className="checkout-summary"><span>변경할 수 없는 주문</span><h2>{order.contract?.snapshot.product.name}</h2><dl><div><dt>참가 소재</dt><dd>{order.contract?.snapshot.item_count}개</dd></div><div><dt>서비스 수수료</dt><dd>0원</dd></div><div className="total"><dt>테스트 결제 합계</dt><dd>{formatWon(order.total_amount)}</dd></div></dl><label className="payment-final-agreement"><input type="checkbox" checked={agreement} onChange={event => setAgreement(event.target.checked)} /><span>포투런 테스트 참가 조건과 결제 금액을 확인했습니다.</span></label><button className="button full" onClick={() => void pay()} disabled={!agreement || !pgAgreement || !sdkReady || busy}>{busy ? "테스트 결제를 여는 중…" : `${formatWon(order.total_amount)} 테스트 결제`}</button><small>결과가 불명확하면 다시 결제하지 않고 서버가 같은 주문을 조회합니다.</small></aside></div>}
  </>;
}
