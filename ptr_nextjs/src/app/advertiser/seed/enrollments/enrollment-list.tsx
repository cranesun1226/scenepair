"use client";

import { ArrowLeft, ArrowUpRight, FlaskConical, Leaf, LoaderCircle, RefreshCw } from "lucide-react";
import { PageHeading } from "@/components/page-heading";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { ApiError } from "@/lib/api";
import { formatWon, getSeedOrders } from "@/lib/billing";
import { usePagedList } from "@/hooks/use-paged-list";

const filters = [
  ["", "전체"], ["awaiting_payment", "결제 대기"], ["confirming", "확인 중"],
  ["queued", "참가 대기"], ["refund_pending", "환급 중"], ["refunded", "환급 완료"],
];

export function EnrollmentList() {
  const router = useRouter();
  const [status, setStatus] = useState("");
  const fetchPage = useCallback((cursor?: string) => getSeedOrders(status, cursor), [status]);
  const { data, loading, loadingMore, error, retry, loadMore } = usePagedList(fetchPage);
  useEffect(() => {
    if (error instanceof ApiError && error.status === 401) router.replace("/login?return_to=/advertiser/seed/enrollments");
    if (error instanceof ApiError && error.code === "CONSENT_REQUIRED") router.replace("/consents");
  }, [error, router]);
  return <>
    <Link className="seed-back" href="/advertiser"><ArrowLeft aria-hidden="true" /> 내 광고</Link>
    <PageHeading title="테스트 참가 내역" eyebrow={<><Leaf aria-hidden="true" /> 참가 관리</>} description="결제를 이어가거나 참가·취소·환급 상태를 확인하세요." actions={<Link className="button secondary" href="/advertiser/billing">광고비 내역 <ArrowUpRight aria-hidden="true" /></Link>} />
    <div className="test-payment-banner"><FlaskConical aria-hidden="true" /><div><strong>실제 청구와 광고 집행 없는 테스트입니다</strong><p>아래 금액과 참가 상태는 테스트 기록이에요.</p></div></div>
    <div className="order-filters" role="group" aria-label="참가 상태 필터">{filters.map(([value, label]) => <button key={value || "all"} className={status === value ? "active" : ""} aria-pressed={status === value} onClick={() => setStatus(value)}>{label}</button>)}</div>
    {Boolean(error) && <div className="billing-list-error" role="alert"><p>{error instanceof Error ? error.message : "참가 내역을 불러오지 못했어요."}</p><button className="button secondary" onClick={() => void retry()}><RefreshCw aria-hidden="true" /> 다시 시도</button></div>}
    {loading && <div className="billing-loading" role="status"><LoaderCircle className="spin" aria-hidden="true" /> 참가 내역을 불러오는 중…</div>}
    {data?.items.length === 0 && !error && <section className="enrollment-empty"><Leaf aria-hidden="true" /><h2>{status ? "이 상태의 참가 내역이 없어요" : "아직 테스트 참가 내역이 없어요"}</h2><p>{status ? "다른 상태를 선택하거나 전체 내역을 확인해주세요." : "광고 준비가 완료되면 승인한 소재로 테스트 참가를 신청할 수 있어요."}</p>{status ? <button className="button secondary" onClick={() => setStatus("")}>전체 참가 보기</button> : <Link className="button" href="/advertiser">내 광고에서 준비하기</Link>}</section>}
    {data && data.items.length > 0 && <div className="enrollment-orders" aria-busy={loadingMore}>{data.items.map(order => <article key={order.id}><div><span className={`order-status order-${order.status}`}>{order.status_label}</span><h2>{order.product_name}</h2><p>신청 {new Intl.DateTimeFormat("ko-KR", { dateStyle: "medium", timeStyle: "short" }).format(new Date(order.created_at))}</p></div><dl><div><dt>참가 소재</dt><dd>{order.item_count}개</dd></div><div><dt>테스트 결제금액</dt><dd>{formatWon(order.total_amount)}</dd></div><div><dt>참가 예약</dt><dd>{formatWon(order.reserved_amount)}</dd></div><div><dt>대기 만료</dt><dd>{order.status === "queued" && order.waiting_expires_at ? new Intl.DateTimeFormat("ko-KR", { dateStyle: "medium" }).format(new Date(order.waiting_expires_at)) : "—"}</dd></div></dl><Link className={`button ${order.status === "awaiting_payment" ? "" : "secondary"}`} href={`/advertiser/seed/orders/${order.id}${order.status === "awaiting_payment" ? "/pay" : ""}`}>{order.status === "awaiting_payment" ? "테스트 결제 계속" : "참가 상세 보기"}</Link></article>)}</div>}
    {data?.next_cursor && <button className="button secondary billing-load-more" type="button" disabled={loadingMore} onClick={() => void loadMore()}>{loadingMore ? "불러오는 중…" : "이전 내역 더 보기"}</button>}
  </>;
}
