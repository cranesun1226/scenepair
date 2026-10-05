"use client";
import { useEffect, useRef, useState } from "react";
import { matchingApi, type BusinessSession } from "@/lib/matching-api";
import { ApiError } from "@/lib/creator-api";
import type { CreditOrder } from "@/lib/credits";

export function PaymentReturn() {
  const [message, setMessage] = useState("결제 결과를 확인하고 있습니다…");
  const [returnUrl, setReturnUrl] = useState("/?tab=creators");
  const [newOrderRequired, setNewOrderRequired] = useState(false);
  const started = useRef(false);
  useEffect(() => {
    if (started.current) return;
    started.current = true;
    const params = new URLSearchParams(location.search);
    // 승인 값은 URL·분석 이벤트·페이지 HTML에 남기지 않는다.
    history.replaceState(history.state, "", location.pathname);
    try {
      const saved = JSON.parse(sessionStorage.getItem("porturun.credit-selection") || "null");
      if (typeof saved?.returnUrl === "string" && saved.returnUrl.startsWith("/?"))
        setReturnUrl(saved.returnUrl);
    } catch {}
    if (params.get("failed")) {
      setMessage("결제가 취소되었거나 완료되지 않았습니다. 잔액은 충전되지 않았습니다.");
      return;
    }
    const order = params.get("orderId"),
      key = params.get("paymentKey"),
      amount = Number(params.get("amount"));
    if (!order || !key || !Number.isInteger(amount) || amount < 1000) {
      setMessage("결제 정보를 확인할 수 없습니다. 크레딧 내역에서 결과를 확인해 주세요.");
      return;
    }
    void (async () => {
      const session = await matchingApi<BusinessSession>("business/auth/me/");
      const result = await matchingApi<{ order: CreditOrder }>(
        `business/credits/orders/${encodeURIComponent(order)}/confirm/`,
        session.csrf_token,
        { payment_key: key, amount },
      );
      setMessage(
        result.order.status === "PAID"
          ? `${result.order.quantity}크레딧을 충전했습니다. 탐색에서 선택을 다시 확인하고 해제해 주세요.`
          : "결제 상태를 확인 중입니다. 크레딧 내역에서 결과를 확인해 주세요.",
      );
    })().catch((error) => {
      if (error instanceof ApiError && error.code === "PURCHASE_CONFIRMATION_REQUIRED") {
        setNewOrderRequired(true);
        setMessage(
          "이 주문의 구매 확인 기록을 확인할 수 없어 새 승인을 진행하지 않았습니다. 크레딧 내역에서 기존 결제 결과를 확인하고, 가입·구매 확인 후 새 충전 주문을 진행해 주세요.",
        );
      } else setMessage("결제 결과를 확인 중입니다. 크레딧 내역의 결과 확인을 이용해 주세요.");
    });
  }, []);
  return (
    <main className="document-page ph-no-capture">
      <h1>크레딧 충전</h1>
      <p role="status">{message}</p>
      <p>
        {newOrderRequired ? (
          <>
            <a className="button primary" href="/?tab=credits">
              가입 확인·새 충전으로 진행
            </a>{" "}
            <a className="button quiet" href={returnUrl}>
              탐색으로 돌아가기
            </a>
          </>
        ) : (
          <>
            <a className="button primary" href={returnUrl}>
              탐색으로 돌아가기
            </a>{" "}
            <a className="button quiet" href="/?tab=credits">
              크레딧 내역
            </a>
          </>
        )}
      </p>
    </main>
  );
}
