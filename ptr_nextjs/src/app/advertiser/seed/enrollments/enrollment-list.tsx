"use client";

import { ArrowLeft, ArrowUpRight, FlaskConical, Leaf, LoaderCircle, RefreshCw } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { formatWon, getSeedOrders, type SeedOrder } from "@/lib/billing";

const filters = [
  ["", "전체"], ["awaiting_payment", "결제 대기"], ["confirming", "확인 중"],
  ["queued", "참가 대기"], ["refund_pending", "환급 중"], ["refunded", "환급 완료"],
];

export function EnrollmentList() {
  const [status, setStatus] = useState("");
  const [orders, setOrders] = useState<SeedOrder[] | null>(null);
  const [cursor, setCursor] = useState<string | null>(null);
  const [error, setError] = useState("");
  const load = useCallback(async () => {
    setError("");
    try {
      const result = await getSeedOrders(status);
      setOrders(result.items);
      setCursor(result.next_cursor);
    }
    catch (caught) { setError(caught instanceof Error ? caught.message : "참가 내역을 불러오지 못했어요."); }
  }, [status]);
  useEffect(() => { void load(); }, [load]);
  async function loadMore() {
    if (!cursor) return;
    const result = await getSeedOrders(status, cursor);
    setOrders(current => [...(current ?? []), ...result.items]);
    setCursor(result.next_cursor);
  }
  return <>
    <Link className="seed-back" href="/advertiser/seed"><ArrowLeft /> Seed 광고 준비</Link>
    <header className="billing-heading compact"><span><Leaf /> SEED ENROLLMENTS</span><h1>테스트 참가 내역</h1><p>주문별 결제 확인, 소재 예약, 전체 취소와 환급 상태를 확인하세요.</p><Link className="button secondary" href="/advertiser/billing">테스트 광고비 내역 <ArrowUpRight /></Link></header>
    <div className="test-payment-banner"><FlaskConical /><div><strong>모든 금액은 테스트 광고비입니다</strong><p>실제 청구와 광고 집행은 발생하지 않습니다.</p></div></div>
    <div className="order-filters" role="group" aria-label="참가 상태 필터">{filters.map(([value, label]) => <button key={value || "all"} className={status === value ? "active" : ""} onClick={() => setStatus(value)}>{label}</button>)}</div>
    {error && <div className="billing-list-error" role="alert"><p>{error}</p><button className="button secondary" onClick={() => void load()}><RefreshCw /> 다시 시도</button></div>}
    {!orders && !error && <div className="billing-loading" role="status"><LoaderCircle className="spin" /> 참가 내역을 불러오는 중…</div>}
    {orders?.length === 0 && <section className="enrollment-empty"><Leaf /><h2>아직 테스트 참가 내역이 없어요</h2><p>준비 완료 소재에서 테스트 참가 신청을 시작할 수 있습니다.</p><Link className="button" href="/advertiser/seed">Seed 준비 목록</Link></section>}
    {orders && orders.length > 0 && <><div className="enrollment-orders">{orders.map(order => <article key={order.id}><div><span className={`order-status order-${order.status}`}>{order.status_label}</span><h2>{order.product_name}</h2><p>신청 {new Intl.DateTimeFormat("ko-KR", { dateStyle: "medium", timeStyle: "short" }).format(new Date(order.created_at))}</p></div><dl><div><dt>참가 소재</dt><dd>{order.item_count}개</dd></div><div><dt>테스트 결제금액</dt><dd>{formatWon(order.total_amount)}</dd></div><div><dt>예약금</dt><dd>{formatWon(order.reserved_amount)}</dd></div><div><dt>대기 만료</dt><dd>{order.status === "queued" && order.waiting_expires_at ? new Intl.DateTimeFormat("ko-KR", { dateStyle: "medium" }).format(new Date(order.waiting_expires_at)) : "—"}</dd></div></dl><Link className="button secondary" href={`/advertiser/seed/orders/${order.id}`}>상세 보기</Link></article>)}</div>{cursor && <button className="button secondary billing-load-more" type="button" onClick={() => void loadMore()}>이전 내역 더 보기</button>}</>}
  </>;
}
