"use client";

import { AlertCircle, ArrowLeft, Clock3, CreditCard, FlaskConical, LoaderCircle, RefreshCw, RotateCcw, X } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";

import { cancelSeedOrder, formatWon, getSeedOrder, refreshSeedPayment, type SeedOrder } from "@/lib/billing";
import { ApiError } from "@/lib/api";

const eventLabels: Record<string, string> = {
  payment_confirmation_requested: "결제 확인 요청",
  payment_confirmed_and_reserved: "결제 확인 및 참가 예약",
  cancel_requested: "주문 전체 취소 요청",
  cancelled_without_charge: "미청구 주문 취소",
  refund_requested: "원결제 환급 요청",
  refund_completed: "원결제 환급 완료",
  operator_refresh: "운영팀 결제 상태 확인 요청",
  operator_cancel: "운영팀 주문 전체 취소 요청",
  operator_refund_remaining: "운영팀 잔여액 환급 요청",
};

export function SeedOrderDetail({ orderId }: { orderId: string }) {
  const router = useRouter();
  const dialog = useRef<HTMLDialogElement>(null);
  const cancelButton = useRef<HTMLButtonElement>(null);
  const [order, setOrder] = useState<SeedOrder | null>(null);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try { setOrder(await getSeedOrder(orderId)); setError(""); }
    catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) router.replace(`/login?return_to=${encodeURIComponent(`/advertiser/seed/orders/${orderId}`)}`);
      else setError(caught instanceof Error ? caught.message : "주문을 불러오지 못했어요.");
    }
  }, [orderId, router]);
  useEffect(() => { void load(); }, [load]);
  useEffect(() => {
    if (!order || !["confirming", "payment_unknown", "cancelling", "refund_pending"].includes(order.status)) return;
    const timer = window.setTimeout(() => void load(), 5_000);
    return () => window.clearTimeout(timer);
  }, [load, order]);

  async function cancel() {
    if (!order) return;
    setBusy("cancel"); setError("");
    try { setOrder(await cancelSeedOrder(order, note)); dialog.current?.close(); }
    catch (caught) { if (caught instanceof ApiError && caught.code === "VERSION_CONFLICT") await load(); else setError(caught instanceof Error ? caught.message : "취소 요청을 저장하지 못했어요."); }
    finally { setBusy(""); }
  }
  async function refresh() {
    if (!order) return;
    setBusy("refresh"); setError("");
    try { await refreshSeedPayment(order); await load(); }
    catch (caught) {
      if (caught instanceof ApiError && ["VERSION_CONFLICT", "REQUEST_IN_PROGRESS", "RATE_LIMITED"].includes(caught.code)) await load();
      else setError(caught instanceof Error ? caught.message : "상태를 확인하지 못했어요.");
    }
    finally { setBusy(""); }
  }

  if (!order) return <>{error ? <section className="billing-load-error" role="alert"><AlertCircle /><h1>주문을 찾을 수 없어요</h1><p>{error}</p><Link className="button secondary" href="/advertiser/seed/enrollments">참가 내역으로</Link></section> : <div className="billing-loading" role="status"><LoaderCircle className="spin" /> 주문과 광고비 내역을 확인하고 있어요…</div>}</>;
  const processing = ["confirming", "payment_unknown", "cancelling", "refund_pending"].includes(order.status);
  return <>
    <Link className="seed-back" href="/advertiser/seed/enrollments"><ArrowLeft /> 테스트 참가 내역</Link>
    <header className="order-heading"><div><span className={`order-status order-${order.status}`}>{processing && <LoaderCircle className="spin" />}{order.status_label}</span><h1>{order.contract?.snapshot.product.name ?? "Seed 테스트 참가"}</h1><p>주문 {order.payment.provider_order_id}</p></div><div>{order.status === "awaiting_payment" && <Link className="button" href={`/advertiser/seed/orders/${order.id}/pay`}><CreditCard /> 테스트 결제 계속</Link>}{order.allowed_actions.includes("refresh_payment") && <button className="button secondary" onClick={() => void refresh()} disabled={Boolean(busy)}><RefreshCw /> 상태 다시 확인</button>}</div></header>
    <div className="test-payment-banner"><FlaskConical /><div><strong>테스트 결제 · 광고는 집행되지 않습니다</strong><p>실제 집행액은 항상 0원이며 이 주문은 테스트 환경 밖에서 사용할 수 없습니다.</p></div></div>
    {processing && <div className="order-processing" role="status"><Clock3 /><div><strong>처리 결과를 확인하고 있어요</strong><p>다시 결제하거나 새 취소 요청을 보낼 필요가 없습니다.</p></div></div>}
    {error && <p className="error" role="alert">{error}</p>}
    <div className="order-detail-grid"><aside className="order-side"><section><span>다음 행동</span><h2>{order.status === "queued" ? "최대 7일 동안 테스트 대기" : order.status === "refunded" ? "환급 처리 완료" : order.status === "awaiting_payment" ? "테스트 결제 필요" : order.status_label}</h2><p>{order.status === "queued" ? "대기 만료 전에도 주문 전체를 취소할 수 있습니다." : order.status === "awaiting_payment" ? "아직 결제하지 않았어요. 같은 주문에서 테스트 결제를 이어가세요." : processing ? "결제사에서 처리 결과를 확인하고 있어요." : "처리 이력에서 지금까지의 진행 내용을 확인할 수 있어요."}</p>{order.status === "queued" && order.waiting_expires_at && <time dateTime={order.waiting_expires_at}>대기 만료 · {new Intl.DateTimeFormat("ko-KR", { dateStyle: "medium", timeStyle: "short" }).format(new Date(order.waiting_expires_at))}</time>}{order.status === "awaiting_payment" && <Link className="button full order-primary-action" href={`/advertiser/seed/orders/${order.id}/pay`}>테스트 결제 계속</Link>}{["refunded", "cancelled", "expired", "payment_failed"].includes(order.status) && <Link className="button secondary order-primary-action" href={`/advertiser/seed/${order.preparation_id}`}>제품 준비로 돌아가기</Link>}</section>{order.allowed_actions.includes("cancel") && <button ref={cancelButton} className="danger-button full" onClick={() => dialog.current?.showModal()}><RotateCcw /> 주문 전체 참가 취소</button>}<Link className="text-link" href="/advertiser/billing">테스트 광고비 내역 보기</Link></aside><div>
      <section className="billing-card"><div className="billing-section-heading"><span>01</span><div><h2>광고비 상태</h2><p>이 주문의 결제·예약·환급 내역이에요.</p></div></div><dl className="money-breakdown"><div><dt>테스트 결제 합계</dt><dd>{formatWon(order.total_amount)}</dd></div><div><dt>참가 예약</dt><dd>{formatWon(order.reserved_amount)}</dd></div><div><dt>환급 처리 중</dt><dd>{formatWon(order.refund_pending_amount)}</dd></div><div><dt>환급 완료</dt><dd>{formatWon(order.refunded_amount)}</dd></div><div><dt>실제 집행액</dt><dd>0원 · 집행 기능 미제공</dd></div></dl></section>
      <section className="billing-card"><div className="billing-section-heading"><span>02</span><div><h2>소재별 참가</h2><p>{order.contract?.snapshot.cohort.name} · Seed v{order.contract?.snapshot.cohort.version}</p></div></div><div className="order-enrollments">{order.contract?.snapshot.items.map(item => { const enrollment = order.enrollments.find(value => value.slot === item.slot); return <article key={item.slot}><a href={enrollment?.asset_url ?? `/api/seed-orders/${order.id}/assets/${item.slot}/`} target="_blank" rel="noreferrer"><img src={`/api/seed-orders/${order.id}/assets/${item.slot}/`} alt={`계약 소재 ${item.slot}: ${item.payload.copy?.headline ?? "광고 이미지"}`} /></a><div><span>소재 {item.slot}{enrollment ? ` · 참가 ${enrollment.id.slice(0, 8)}` : ""}</span><strong>{item.payload.copy?.headline}</strong><p>{formatWon(item.amount)} {enrollment?.status === "queued" ? "예약" : enrollment?.status === "cancelled" ? "예약 해제" : "결제 확인 전"}</p></div></article>; })}</div></section>
      <section className="billing-card"><h2>처리 이력</h2><ol className="billing-timeline">{order.events?.length ? order.events.map(event => <li key={`${event.type}-${event.occurred_at}`}><span /><div><strong>{eventLabels[event.type] ?? event.type}</strong><time dateTime={event.occurred_at}>{new Intl.DateTimeFormat("ko-KR", { dateStyle: "medium", timeStyle: "short" }).format(new Date(event.occurred_at))}</time></div></li>) : <li><span /><div><strong>주문 생성</strong><time dateTime={order.created_at}>{new Intl.DateTimeFormat("ko-KR", { dateStyle: "medium", timeStyle: "short" }).format(new Date(order.created_at))}</time></div></li>}</ol></section>
    </div></div>
    <dialog ref={dialog} aria-labelledby="cancel-order-title" className="cancel-order-dialog" onClose={() => cancelButton.current?.focus()}><button className="dialog-close" aria-label="취소 확인 닫기" onClick={() => dialog.current?.close()}><X /></button><RotateCcw /><h2 id="cancel-order-title">주문 전체를 취소할까요?</h2><p>{order.status === "awaiting_payment" ? "아직 결제하지 않은 주문을 취소합니다. 환급할 금액은 없어요." : `소재 ${order.contract?.snapshot.item_count}개의 참가를 함께 취소하고 ${formatWon(order.total_amount)}의 테스트 결제를 되돌립니다. 일부 소재만 취소할 수 없습니다.`}</p><label><span>운영 참고 메모 · 선택</span><textarea value={note} onChange={event => setNote(event.target.value)} maxLength={300} rows={3} placeholder="개인정보를 입력하지 마세요." /></label>{error && <p className="error" role="alert">{error}</p>}<div><button className="button secondary" onClick={() => dialog.current?.close()}>{order.status === "awaiting_payment" ? "주문 유지" : "계속 참가"}</button><button className="danger-button solid" onClick={() => void cancel()} disabled={busy === "cancel"}>{busy === "cancel" ? "취소 요청 중…" : "전체 참가 취소"}</button></div></dialog>
  </>;
}
