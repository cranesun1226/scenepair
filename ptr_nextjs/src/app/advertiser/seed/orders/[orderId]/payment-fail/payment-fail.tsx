"use client";

import { AlertCircle } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";

const messages: Record<string, string> = {
  PAY_PROCESS_CANCELED: "테스트 결제를 취소했습니다.",
  PAY_PROCESS_ABORTED: "테스트 카드 인증을 완료하지 못했어요.",
  REJECT_CARD_COMPANY: "테스트 카드 승인이 거절됐어요.",
};

export function PaymentFail({ orderId }: { orderId: string }) {
  const params = useSearchParams();
  const [message, setMessage] = useState("테스트 결제 창을 완료하지 못했어요.");
  useEffect(() => {
    setMessage(messages[params.get("code") ?? ""] ?? "테스트 결제 창을 완료하지 못했어요.");
    window.history.replaceState({}, "", `/advertiser/seed/orders/${orderId}/payment-fail`);
  }, [orderId, params]);
  return <section className="payment-result"><AlertCircle /><span>테스트 결제 · 실제 청구 없음</span><h1>{message}</h1><p>결제가 완료되었는지 주문 상태를 먼저 확인해주세요. 결제 대기 상태라면 같은 주문에서 다시 진행할 수 있어요.</p><div><Link className="button" href={`/advertiser/seed/orders/${orderId}`}>주문 상태 확인</Link><Link className="button secondary" href={`/advertiser/seed/orders/${orderId}/pay`}>결제 화면 다시 보기</Link></div></section>;
}
