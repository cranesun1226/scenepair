"use client";
import { useEffect, useRef, useState } from "react";
import { number, timestamp } from "@/lib/creator-api";
import { matchingApi } from "@/lib/matching-api";
import {
  quoteApi,
  walletApi,
  type CreditWallet,
  type QuoteSelection,
  type UnlockQuote,
} from "@/lib/credits";
import { LoadingState, Placeholder, PlaceholderLines } from "./loading-state";
import { Modal } from "./ui";
import { TopupDialog } from "./credit-wallet";
import { PurchaseNotice } from "./purchase-notice";
import { purchaseConfirmation } from "@/lib/legal";

export function UnlockDialog({
  csrf,
  selection,
  onClose,
  onUnlocked,
}: {
  csrf: string;
  selection: QuoteSelection;
  onClose: () => void;
  onUnlocked: () => void;
}) {
  const [quote, setQuote] = useState<UnlockQuote>();
  const [wallet, setWallet] = useState<CreditWallet>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [topup, setTopup] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const [acknowledged, setAcknowledged] = useState(false);
  const confirming = useRef(false);
  useEffect(() => {
    let canceled = false;
    setLoading(true);
    setError("");
    setQuote(undefined);
    void Promise.all([quoteApi(csrf, selection), walletApi()])
      .then(([result, value]) => {
        if (!canceled) {
          setQuote(result.quote);
          setWallet(value);
        }
      })
      .catch((e) => {
        if (!canceled) setError(e.message);
      })
      .finally(() => {
        if (!canceled) setLoading(false);
      });
    return () => {
      canceled = true;
    };
  }, [csrf, selection, refresh]);
  async function confirm() {
    if (!quote || confirming.current) return;
    confirming.current = true;
    setBusy(true);
    setError("");
    try {
      await matchingApi(`business/credits/unlock-quotes/${quote.id}/confirm/`, csrf, {
        purchase: purchaseConfirmation(),
      });
      onUnlocked();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      confirming.current = false;
      setBusy(false);
    }
  }
  if (topup && wallet)
    return (
      <TopupDialog
        csrf={csrf}
        wallet={wallet}
        onClose={() => {
          setTopup(false);
          setRefresh((v) => v + 1);
        }}
      />
    );
  const insufficient = !!quote && !!wallet && quote.required_credits > wallet.balance;
  return (
    <Modal title="채널 해제 확인" busy={busy} onClose={onClose}>
      <div className="credit-quote" aria-busy={busy || loading}>
        {quote ? (
          <>
            <p>
              선택 {quote.channels.length}개 · 해제 가능{" "}
              {quote.channels.length - quote.excluded_count}개
              {quote.excluded_count ? ` · 제외 ${quote.excluded_count}개` : ""}
            </p>
            <dl>
              <div>
                <dt>광고 집행 예상 보수</dt>
                <dd>
                  {quote.channels.some((row) => row.eligible && !row.price)
                    ? "보수 협의 필요"
                    : `${number(quote.advertising_total)}원`}
                </dd>
              </div>
              <div>
                <dt>채널 해제 비용</dt>
                <dd>
                  {number(quote.required_credits)}크레딧 · {number(quote.unlock_amount)}원
                </dd>
              </div>
              <div>
                <dt>현재 잔액</dt>
                <dd>{number(wallet?.balance || 0)}크레딧</dd>
              </div>
            </dl>
            <p className="small-muted">
              광고 집행 보수는 인플루언서와 별도 협의·지급합니다. 여기서는 채널 열람권만 사용합니다.
              해제 후 7일 동안 최신 분석과 새 접촉이 가능하며, 이미 해제한 채널은 다시 차감하거나
              기간을 연장하지 않습니다.
            </p>
            {quote.channels.some((row) => row.reason && row.eligible) ? (
              <p className="notice">
                현재 분석 미제공 채널이 포함되어 있습니다. 개별 해제하면 새 대화 권한을 이용할 수
                있지만 분석 제공을 보장하지 않습니다.
              </p>
            ) : null}
            <ul className="credit-quote-channels">
              {quote.channels.map((row) => (
                <li key={row.channel_id}>
                  <span>{row.title}</span>
                  <span>
                    {!row.eligible
                      ? row.reason === "CHANNEL_DISCONNECTED"
                        ? "연결 해제 · 제외"
                        : "지표 미제공 · 제외"
                      : row.charged
                        ? "1크레딧"
                        : "해제 중 · 추가 차감 없음"}
                  </span>
                </li>
              ))}
            </ul>
            <p className="small-muted">
              견적 유효 {timestamp(quote.expires_at)} · 미산정으로 제외된 채널은 하위 순위로
              보충하지 않습니다.
            </p>
            {insufficient ? (
              <p role="status">
                잔액이 부족합니다. 선택은 유지됩니다. 충전 후 새 견적을 확인해 주세요.
              </p>
            ) : null}
            <PurchaseNotice checked={acknowledged} onChange={setAcknowledged} />
            <div className="credit-presets">
              <button
                className="button primary"
                disabled={
                  busy ||
                  loading ||
                  !acknowledged ||
                  insufficient ||
                  !quote.channels.some((r) => r.eligible)
                }
                onClick={() => void confirm()}
              >
                {quote.required_credits
                  ? `${quote.required_credits}크레딧 사용하고 해제`
                  : "해제 상태 확인"}
              </button>
              <button
                className="button quiet"
                disabled={busy || loading || !wallet?.writes_enabled}
                onClick={() => setTopup(true)}
              >
                충전
              </button>
              <button
                className="button quiet"
                disabled={busy || loading}
                onClick={() => setRefresh((v) => v + 1)}
              >
                새 견적 확인
              </button>
            </div>
          </>
        ) : loading && !error ? (
          <LoadingState label="전체 후보에서 해제 견적을 계산하고 있습니다…">
            <p>
              <Placeholder />
            </p>
            <dl>
              {["광고 집행 예상 보수", "채널 해제 비용", "현재 잔액"].map((label) => (
                <div key={label}>
                  <dt>{label}</dt>
                  <dd>
                    <Placeholder />
                  </dd>
                </div>
              ))}
            </dl>
            <PlaceholderLines count={4} />
            <Placeholder className="skeleton-button" />
          </LoadingState>
        ) : null}
        {error ? (
          <p role="alert">
            {error}
            {!quote ? (
              <button
                className="inline-action"
                disabled={busy || loading}
                onClick={() => setRefresh((v) => v + 1)}
              >
                다시 불러오기
              </button>
            ) : null}
          </p>
        ) : null}
      </div>
    </Modal>
  );
}
