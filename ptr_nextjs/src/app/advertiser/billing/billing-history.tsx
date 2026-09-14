"use client";

import { ArrowLeft, FlaskConical, LoaderCircle, RefreshCw, WalletCards } from "lucide-react";
import { PageHeading } from "@/components/page-heading";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { ApiError } from "@/lib/api";
import { formatWon, getBillingBalance, getBillingTransactions, type BillingBalance } from "@/lib/billing";
import { usePagedList } from "@/hooks/use-paged-list";

const transactionLabels: Record<string, string> = { capture: "결제 확인", reserve: "참가 예약", release: "예약 해제", refund_hold: "환급 요청", refund_settle: "환급 완료" };

export function BillingHistory() {
  const router = useRouter();
  const [balance, setBalance] = useState<BillingBalance | null>(null);
  const [balanceError, setBalanceError] = useState<unknown>(null);
  const list = usePagedList(getBillingTransactions);
  const error = balanceError || list.error;
  const loadBalance = useCallback(async () => {
    setBalanceError(null);
    try { setBalance(await getBillingBalance()); }
    catch (caught) { setBalanceError(caught); }
  }, []);
  useEffect(() => { void loadBalance(); }, [loadBalance]);
  useEffect(() => {
    if (error instanceof ApiError && error.status === 401) router.replace("/login?return_to=/advertiser/billing");
    if (error instanceof ApiError && error.code === "CONSENT_REQUIRED") router.replace("/consents");
  }, [error, router]);
  const retry = () => { if (balanceError) void loadBalance(); if (list.error) void list.retry(); };
  return <>
    <Link className="seed-back" href="/advertiser/seed/enrollments"><ArrowLeft aria-hidden="true" /> 테스트 참가 내역</Link>
    <PageHeading title="테스트 광고비 내역" eyebrow={<><WalletCards aria-hidden="true" /> 광고비 관리</>} description="참가에 예약된 금액과 취소 후 환급 상태를 확인하세요." />
    <div className="test-payment-banner"><FlaskConical aria-hidden="true" /><div><strong>실제 결제나 현금 잔액이 아닌 테스트 기록입니다</strong><p>실제 카드 청구와 광고 집행은 발생하지 않아요.</p></div></div>
    {Boolean(error) && <div className="billing-list-error" role="alert"><p>{error instanceof Error ? error.message : "광고비 내역을 불러오지 못했어요."}</p><button className="button secondary" onClick={retry}><RefreshCw aria-hidden="true" /> 다시 시도</button></div>}
    {!balance && !balanceError && <div className="billing-loading" role="status"><LoaderCircle className="spin" aria-hidden="true" /> 광고비 내역을 확인하는 중…</div>}
    {balance && <div className="balance-grid"><article><span>예약되지 않은 금액</span><strong>{formatWon(balance.available)}</strong><small>환급 처리 중인 금액 제외</small></article><article><span>참가 예약</span><strong>{formatWon(balance.reserved)}</strong><small>신청한 소재에 배정된 금액</small></article><article><span>환급 처리 중</span><strong>{formatWon(balance.refund_pending)}</strong><small>취소 후 확인 중인 금액</small></article><article><span>누적 테스트 결제</span><strong>{formatWon(balance.total_paid)}</strong><small>실제 청구 없음</small></article><article><span>누적 환급</span><strong>{formatWon(balance.total_refunded)}</strong><small>취소 처리가 끝난 금액</small></article></div>}
    <section className="billing-transactions"><div><h2>거래 내역</h2><p>주문 보기를 누르면 참가 소재와 처리 상태를 확인할 수 있어요.</p></div>
      {list.loading && <p role="status">거래 내역을 불러오는 중…</p>}
      {list.data && (list.data.items.length ? <table className="billing-ledger"><caption className="sr-only">테스트 광고비 거래 내역</caption><thead><tr><th scope="col">일시</th><th scope="col">종류</th><th scope="col">금액</th><th scope="col">주문</th></tr></thead><tbody>{list.data.items.map(item => <tr key={item.id}><td data-label="일시"><time dateTime={item.occurred_at}>{new Intl.DateTimeFormat("ko-KR", { dateStyle: "short", timeStyle: "short" }).format(new Date(item.occurred_at))}</time></td><td data-label="종류">{transactionLabels[item.type]}</td><td data-label="금액"><strong>{formatWon(item.amount)}</strong></td><td data-label="주문"><Link className="text-link" href={`/advertiser/seed/orders/${item.order_id}`}>주문 보기<span className="sr-only"> · {item.order_id.slice(0, 8)}</span></Link></td></tr>)}</tbody></table> : <div className="transaction-empty"><p>아직 테스트 결제 내역이 없어요.</p><Link className="text-link" href="/advertiser/seed/enrollments">참가 내역 확인하기</Link></div>)}
      {list.data?.next_cursor && <button className="button secondary billing-load-more" type="button" disabled={list.loadingMore} onClick={() => void list.loadMore()}>{list.loadingMore ? "불러오는 중…" : "이전 거래 더 보기"}</button>}
    </section>
  </>;
}
