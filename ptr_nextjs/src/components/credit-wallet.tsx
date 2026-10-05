"use client";
import { CreditWalletContentLoading } from "./console-loading";
import { PurchaseNotice } from "./purchase-notice";
import { SupplyHistory } from "./supply-history";
import { purchaseConfirmation } from "@/lib/legal";

import { useEffect, useId, useRef, useState } from "react";
import { flushSync } from "react-dom";
import { number, timestamp } from "@/lib/creator-api";
import { matchingApi } from "@/lib/matching-api";
import {
  loadToss,
  walletApi,
  type CreditOrder,
  type CreditWallet,
  type PaymentMethodWidget,
  type PaymentWidgets,
} from "@/lib/credits";
import { LegalNotice, Modal, SectionHeader } from "./ui";

const STATUS: Record<string, string> = {
  CREATED: "결제 대기",
  CONFIRMING: "결과 확인 중",
  PAID: "충전 완료",
  FAILED: "결제 실패",
  CANCELED: "전액 환불",
  REVIEW: "운영 확인",
  PENDING: "환불 확인 중",
  DONE: "환불 완료",
};
const KINDS: Record<string, string> = {
  TOPUP: "충전",
  UNLOCK: "채널 해제",
  REFUND_HOLD: "환불 예약",
  REFUND_DONE: "환불 완료",
  REFUND_RELEASE: "환불 예약 해제",
};

export function CreditWalletPanel({ csrf }: { csrf: string }) {
  const [wallet, setWallet] = useState<CreditWallet>();
  const [error, setError] = useState("");
  const [topup, setTopup] = useState(false);
  const [refund, setRefund] = useState<CreditOrder>();
  const [qty, setQty] = useState(1);
  const [busy, setBusy] = useState(false);
  const refundKey = useRef("");
  const generation = useRef(0);
  const [retry, setRetry] = useState(0);
  async function reload(signal?: AbortSignal) {
    const owner = generation.current;
    setError("");
    try {
      const value = await walletApi(0, signal);
      if (!signal?.aborted && owner === generation.current) setWallet(value);
    } catch (e) {
      if (!signal?.aborted && owner === generation.current) setError((e as Error).message);
    }
  }
  async function loadHistory() {
    if (wallet?.next_offset == null) return;
    const owner = generation.current;
    setBusy(true);
    try {
      const next = await walletApi(wallet.next_offset);
      if (owner !== generation.current) return;
      setWallet((current) =>
        current
          ? {
              ...next,
              orders: [...current.orders, ...next.orders],
              refunds: [...current.refunds, ...next.refunds],
              entries: [...current.entries, ...next.entries],
            }
          : next,
      );
    } catch (e) {
      if (owner === generation.current) setError((e as Error).message);
    } finally {
      if (owner === generation.current) setBusy(false);
    }
  }
  useEffect(() => {
    const controller = new AbortController();
    generation.current++;
    const clear = () => {
      generation.current++;
      controller.abort();
      setWallet(undefined);
      setTopup(false);
      setRefund(undefined);
      setError("권한을 확인한 뒤 다시 불러와 주세요.");
    };
    void reload(controller.signal);
    window.addEventListener("porturun:access-reset", clear);
    return () => {
      generation.current++;
      controller.abort();
      window.removeEventListener("porturun:access-reset", clear);
    };
  }, [csrf, retry]);
  async function requestRefund() {
    if (!refund) return;
    setBusy(true);
    setError("");
    try {
      await matchingApi(`business/credits/orders/${refund.id}/refunds/`, csrf, {
        quantity: qty,
        client_key: refundKey.current,
      });
      setRefund(undefined);
      await reload();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="credit-wallet ph-no-capture" aria-label="크레딧">
      <SectionHeader
        title="크레딧"
        description="1크레딧 1,000원 · 부가세 포함 · 크레딧 유효기간 없음"
      />
      {error ? (
        <p role="alert" className="notice">
          {error}{" "}
          <button className="inline-action" onClick={() => setRetry((v) => v + 1)}>
            다시 불러오기
          </button>
        </p>
      ) : null}
      {wallet ? (
        <>
          <div className="credit-balance">
            <p>
              사용 가능 <strong>{number(wallet.balance)} 크레딧</strong>
              {wallet.reserved ? <small>환불 확인 중 {number(wallet.reserved)}개</small> : null}
            </p>
            <button
              className="button primary"
              disabled={!wallet.writes_enabled || wallet.review_required}
              onClick={() => setTopup(true)}
            >
              충전
            </button>
          </div>
          {!wallet.enabled ? (
            <p className="small-muted">
              크레딧 서비스를 준비 중입니다. 인플루언서는 무료로 이용합니다.
            </p>
          ) : !wallet.writes_enabled ? (
            <p role="status">
              현재 신규 충전·해제를 이용할 수 없습니다. 기존 결제 내역은 아래에서 확인해 주세요.
            </p>
          ) : null}
          {wallet.review_required ? (
            <p role="status">
              결제와 잔액을 확인 중입니다. 확인이 끝나면 충전·사용·환불을 다시 이용할 수 있습니다.
            </p>
          ) : null}
          <p className="small-muted">
            채널 하나를 해제하면 7일 동안 최신 분석을 보고 새 대화를 시작할 수 있습니다. 기간 중에는
            다시 차감하지 않습니다. 기존 대화와 인플루언서가 먼저 보낸 문의의 응답은 무료입니다.
          </p>
          <h3>충전·환불</h3>
          <ul className="credit-history">
            {wallet.orders.map((order) => (
              <li key={order.id}>
                <div>
                  <strong>
                    {number(order.quantity)}크레딧 · {number(order.amount)}원
                  </strong>
                  <small>
                    {order.receipt_url ? (
                      <a href={order.receipt_url} target="_blank" rel="noreferrer">
                        영수증 확인
                      </a>
                    ) : null}{" "}
                    {timestamp(order.created_at)} · {STATUS[order.status] || order.status}
                  </small>
                  <small>
                    미사용 {order.remaining}개
                    {order.reserved ? ` · 환불 예약 ${order.reserved}개` : ""}
                    {order.refunded_amount ? ` · 환불 ${number(order.refunded_amount)}원` : ""}
                  </small>
                </div>
                {order.status === "PAID" && order.remaining > 0 ? (
                  <button
                    className="button quiet"
                    disabled={wallet.review_required || !!order.reserved}
                    onClick={() => {
                      refundKey.current = crypto.randomUUID();
                      setRefund(order);
                      setQty(order.remaining);
                    }}
                  >
                    미사용 환불
                  </button>
                ) : ["CREATED", "CONFIRMING"].includes(order.status) ? (
                  <button
                    className="button quiet"
                    onClick={() =>
                      void matchingApi(`business/credits/orders/${order.id}/recover/`, csrf, {})
                        .then(() => reload())
                        .catch((e) => setError(e.message))
                    }
                  >
                    결과 확인
                  </button>
                ) : null}
              </li>
            ))}
          </ul>
          {wallet.refunds.length ? (
            <ul className="credit-history">
              {wallet.refunds.map((r) => (
                <li key={r.id}>
                  <span>
                    {r.quantity}개 · {number(r.amount)}원 환불
                  </span>
                  <span>{STATUS[r.status] || r.status}</span>
                </li>
              ))}
            </ul>
          ) : null}
          <h3>크레딧 내역</h3>
          <ul className="credit-history">
            {wallet.entries.map((e) => (
              <li key={e.id}>
                <span>
                  {KINDS[e.kind] || e.kind}
                  <small>{timestamp(e.created_at)}</small>
                </span>
                <span>
                  {e.delta > 0 ? "+" : ""}
                  {e.delta}개 · 잔액 {e.balance_after}개
                </span>
              </li>
            ))}
          </ul>
          <LegalNotice />
          <SupplyHistory />
          {wallet.next_offset != null ? (
            <button className="button quiet" disabled={busy} onClick={() => void loadHistory()}>
              이전 내역 더 보기
            </button>
          ) : null}
        </>
      ) : !error ? (
        <CreditWalletContentLoading />
      ) : null}
      {topup && wallet ? (
        <TopupDialog csrf={csrf} wallet={wallet} onClose={() => setTopup(false)} />
      ) : null}
      {refund ? (
        <Modal title="미사용 크레딧 환불" busy={busy} onClose={() => setRefund(undefined)}>
          <p>
            이 주문의 미사용 {refund.remaining}개 중 원결제 수단으로 환불합니다. 확인 중인 크레딧은
            사용할 수 없습니다.
          </p>
          <label>
            환불 수량
            <input
              type="number"
              min={1}
              max={refund.remaining}
              value={qty}
              onChange={(e) => {
                setQty(Number(e.target.value));
                refundKey.current = crypto.randomUUID();
              }}
            />
          </label>
          <p>{number(qty * 1000)}원</p>
          <button
            className="button primary"
            disabled={busy || !Number.isInteger(qty) || qty < 1 || qty > refund.remaining}
            onClick={() => void requestRefund()}
          >
            환불 요청
          </button>
        </Modal>
      ) : null}
    </section>
  );
}

export function TopupDialog({
  csrf,
  wallet,
  onClose,
}: {
  csrf: string;
  wallet: CreditWallet;
  onClose: () => void;
}) {
  const [qty, setQty] = useState(10);
  const [acknowledged, setAcknowledged] = useState(false);
  const [order, setOrder] = useState<CreditOrder>();
  const [ready, setReady] = useState(false);
  const [busy, setBusy] = useState(false);
  const [redirecting, setRedirecting] = useState(false);
  const [error, setError] = useState("");
  const widgets = useRef<PaymentWidgets>(null);
  const paymentMethod = useRef<PaymentMethodWidget>(null);
  const orderRequest = useRef<{ quantity: number; key: string }>(null);
  const [widgetRetry, setWidgetRetry] = useState(0);
  const id = useId().replace(/[^a-zA-Z0-9]/g, "");
  useEffect(() => {
    if (!order || !wallet.client_key) return;
    setReady(false);
    setError("");
    let canceled = false;
    const rendered: { destroy(): void }[] = [];
    void (async () => {
      await loadToss();
      if (canceled) return;
      const instance = window.TossPayments!(wallet.client_key!).widgets({
        customerKey: wallet.customer_key,
      });
      widgets.current = instance;
      await instance.setAmount({ currency: "KRW", value: order.amount });
      if (canceled) return;
      const method = await instance.renderPaymentMethods({
        selector: `#methods-${id}`,
        variantKey: "DEFAULT",
      });
      if (canceled) {
        method.destroy();
        return;
      }
      paymentMethod.current = method;
      rendered.push(method);
      const agreement = await instance.renderAgreement({
        selector: `#agreement-${id}`,
        variantKey: "AGREEMENT",
      });
      if (canceled) {
        agreement.destroy();
        return;
      }
      rendered.push(agreement);
      if (!canceled) setReady(true);
      else rendered.forEach((item) => item.destroy());
    })().catch(() => {
      if (!canceled) setError("결제창을 불러오지 못했습니다. 다시 시도해 주세요.");
    });
    return () => {
      canceled = true;
      rendered.forEach((item) => item.destroy());
      widgets.current = null;
      paymentMethod.current = null;
    };
  }, [order, wallet.client_key, wallet.customer_key, id, widgetRetry]);
  async function start() {
    setBusy(true);
    setError("");
    if (orderRequest.current?.quantity !== qty)
      orderRequest.current = { quantity: qty, key: crypto.randomUUID() };
    try {
      setOrder(
        (
          await matchingApi<{ order: CreditOrder }>("business/credits/orders/", csrf, {
            quantity: qty,
            client_key: orderRequest.current.key,
            purchase: purchaseConfirmation(),
          })
        ).order,
      );
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function pay() {
    if (!order || !widgets.current || !paymentMethod.current) return;
    setBusy(true);
    setError("");
    try {
      const selected = await paymentMethod.current.getSelectedPaymentMethod();
      if (
        ![
          "CARD",
          "TOSSPAY",
          "NAVERPAY",
          "SAMSUNGPAY",
          "LPAY",
          "KAKAOPAY",
          "PAYCO",
          "SSG",
          "APPLEPAY",
          "PINPAY",
          "KBPAY",
        ].includes(selected.code)
      ) {
        setError("국내 카드 또는 간편결제를 선택해 주세요.");
        setBusy(false);
        return;
      }
      // native dialog 바깥의 제공자 iframe은 가려진다. PC·모바일 모두 현재 창으로 이동한다.
      // 주문은 서버에 저장되어 있다. 의도한 결제 이동에서만 폼 이탈 경고를 해제한다.
      flushSync(() => setRedirecting(true));
      await widgets.current.requestPayment({
        orderId: order.id,
        orderName: `포투런 ${order.quantity}크레딧`,
        successUrl: location.origin + "/payments/return",
        failUrl: location.origin + "/payments/return?failed=1",
        windowTarget: "self",
      });
    } catch {
      setRedirecting(false);
      setBusy(false);
      setError("결제가 취소되었거나 완료되지 않았습니다. 다시 시도할 수 있습니다.");
    }
  }
  return (
    <Modal title="크레딧 충전" busy={busy} allowNavigation={redirecting} onClose={onClose}>
      <div className="credit-checkout">
        {wallet.payment_mode === "test" ? (
          <p className="notice">테스트 결제입니다. 실제 금액은 청구되지 않습니다.</p>
        ) : null}
        {!order ? (
          <>
            <div className="credit-presets">
              {[1, 10, 50, 100].map((n) => (
                <button
                  type="button"
                  key={n}
                  className={qty === n ? "chip active" : "chip"}
                  aria-pressed={qty === n}
                  onClick={() => setQty(n)}
                >
                  {n}개
                </button>
              ))}
            </div>
            <label>
              직접 입력 · 1~1,000개
              <input
                type="number"
                min={1}
                max={1000}
                step={1}
                value={qty}
                onChange={(e) => setQty(Number(e.target.value))}
              />
            </label>
            <p>
              충전 {number(qty)}개 · <strong>{number(qty * 1000)}원</strong> (부가세 포함)
            </p>
            <p className="small-muted">
              미사용 크레딧은 원화로 환불합니다. 공급된 이용권의 단순 변심 환불 제한은 법적 요건을
              충족하는 범위에 적용하며, 미공급·중복결제 등 법정 반환 권리는 유지됩니다.
            </p>
            <PurchaseNotice checked={acknowledged} onChange={setAcknowledged} />
            <button
              className="button primary"
              disabled={
                busy ||
                !acknowledged ||
                !Number.isInteger(qty) ||
                qty < 1 ||
                qty > 1000 ||
                !wallet.writes_enabled
              }
              onClick={() => void start()}
            >
              결제 수단 선택
            </button>
          </>
        ) : (
          <>
            <p>
              {order.quantity}개 · {number(order.amount)}원
            </p>
            <div id={`methods-${id}`} />
            <div id={`agreement-${id}`} />
            <button className="button primary" disabled={!ready || busy} onClick={() => void pay()}>
              {number(order.amount)}원 결제
            </button>
          </>
        )}
        {error ? (
          <>
            <p role="alert">{error}</p>
            {order && !ready ? (
              <button
                type="button"
                className="button quiet"
                disabled={busy}
                onClick={() => setWidgetRetry((value) => value + 1)}
              >
                결제창 다시 불러오기
              </button>
            ) : null}
          </>
        ) : order && !ready ? (
          <p role="status">결제 수단을 불러오고 있습니다…</p>
        ) : null}
        <LegalNotice />
      </div>
    </Modal>
  );
}
