"use client";

import { ArrowLeft, FlaskConical, LoaderCircle, RefreshCw, WalletCards } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { formatWon, getBillingBalance, getBillingTransactions, type BillingBalance, type BillingTransaction } from "@/lib/billing";

const transactionLabels: Record<string, string> = { capture: "결제 확인", reserve: "참가 예약", release: "예약 해제", refund_hold: "환급 요청", refund_settle: "환급 완료" };

export function BillingHistory() {
  const [balance, setBalance] = useState<BillingBalance | null>(null);
  const [transactions, setTransactions] = useState<BillingTransaction[] | null>(null);
  const [cursor, setCursor] = useState<string | null>(null);
  const [error, setError] = useState("");
  const load = useCallback(async () => {
    setError("");
    try {
      const [nextBalance, nextTransactions] = await Promise.all([getBillingBalance(), getBillingTransactions()]);
      setBalance(nextBalance); setTransactions(nextTransactions.items); setCursor(nextTransactions.next_cursor);
    } catch (caught) { setError(caught instanceof Error ? caught.message : "광고비 내역을 불러오지 못했어요."); }
  }, []);
  useEffect(() => { void load(); }, [load]);
  async function loadMore() {
    if (!cursor) return;
    const result = await getBillingTransactions(cursor);
    setTransactions(current => [...(current ?? []), ...result.items]);
    setCursor(result.next_cursor);
  }
  return <>
    <Link className="seed-back" href="/advertiser/seed/enrollments"><ArrowLeft /> 테스트 참가 내역</Link>
    <header className="billing-heading compact"><span><WalletCards /> TEST BILLING</span><h1>테스트 광고비 내역</h1><p>결제 귀속과 소재별 예약, 환급 처리 상태를 이중 원장 기준으로 표시합니다.</p></header>
    <div className="test-payment-banner"><FlaskConical /><div><strong>실제 예치금이나 출금 가능 잔액이 아닙니다</strong><p>임의 충전·송금·인출 기능은 제공하지 않으며 실제 광고 집행액은 항상 0원입니다.</p></div></div>
    {error && <div className="billing-list-error" role="alert"><p>{error}</p><button className="button secondary" onClick={() => void load()}><RefreshCw /> 다시 시도</button></div>}
    {!balance && !error && <div className="billing-loading" role="status"><LoaderCircle className="spin" /> 원장 잔액을 확인하는 중…</div>}
    {balance && <div className="balance-grid"><article><span>사용 가능</span><strong>{formatWon(balance.available)}</strong><small>환급 대기액 제외</small></article><article><span>참가 예약</span><strong>{formatWon(balance.reserved)}</strong><small>소재별 잠금</small></article><article><span>환급 처리 중</span><strong>{formatWon(balance.refund_pending)}</strong><small>사용 불가</small></article><article><span>누적 테스트 결제</span><strong>{formatWon(balance.total_paid)}</strong><small>실제 청구 없음</small></article><article><span>누적 환급</span><strong>{formatWon(balance.total_refunded)}</strong><small>테스트 원결제 취소</small></article></div>}
    {transactions && <section className="billing-transactions"><div><h2>거래 내역</h2><p>예약 이동은 결제액에 중복 합산하지 않습니다.</p></div>{transactions.length ? <div role="table" aria-label="테스트 광고비 거래"><div className="transaction-head" role="row"><span>일시</span><span>종류</span><span>주문</span><span>참가</span><span>금액</span><span>Transaction ID</span></div>{transactions.map(item => <Link role="row" key={item.id} href={`/advertiser/seed/orders/${item.order_id}`}><time dateTime={item.occurred_at}>{new Intl.DateTimeFormat("ko-KR", { dateStyle: "short", timeStyle: "short" }).format(new Date(item.occurred_at))}</time><span>{transactionLabels[item.type]}</span><span>{item.order_id.slice(0, 8)}</span><span>{item.enrollment_ids.length > 1 ? `${item.enrollment_ids.length}개 참가` : item.enrollment_ids[0]?.slice(0, 8) ?? "—"}</span><strong>{formatWon(item.amount)}</strong><code title={item.id}>{item.id}</code></Link>)}</div> : <div className="transaction-empty">아직 확인된 테스트 광고비 거래가 없습니다.</div>}{cursor && <button className="button secondary billing-load-more" type="button" onClick={() => void loadMore()}>이전 거래 더 보기</button>}</section>}
  </>;
}
