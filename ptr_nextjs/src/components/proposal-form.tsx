"use client";

import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import { ApiError } from "@/lib/creator-api";
import {
  matchingApi,
  type Advertiser,
  type Collaboration,
  type CreatorChannel,
  type ContactThread,
  type Offer,
} from "@/lib/matching-api";
import { PPL_TYPES } from "@/lib/matching-options";
import { validateApplicationInput, validateProposalInput } from "@/lib/safety";
import { afterFormSaved, useFormProtection } from "./use-unsaved-changes";
import { ExactFeeInput } from "./fee-exact";
import { FeeRangePicker, type FeeRange, type FeeRangeActions } from "./fee-range";
import { proposalDeliveryConsent, UNLINKED_PROPOSAL_NOTICE } from "@/lib/proposal-routing";
import { LoadingState, Placeholder } from "./loading-state";
import { Select } from "./ui";

type Props = {
  side: "business" | "creator";
  csrf: string;
  channelId: string;
  channelName: string;
  channelEligible?: boolean;
  showSenderSummary?: boolean;
  advertiserId?: string;
  advertiserName?: string;
  accountLinked?: boolean;
  deliveryAvailable?: boolean;
  inquiryId?: string;
  initialType?: string | null;
  onChanged: (thread?: string, replacedThread?: string) => Promise<void>;
  onOpenThread: (id: string) => void;
};
export function ProposalForm({
  side,
  csrf,
  channelId,
  channelName,
  channelEligible,
  showSenderSummary = true,
  advertiserId,
  advertiserName,
  accountLinked,
  deliveryAvailable,
  inquiryId,
  initialType,
  onChanged,
  onOpenThread,
}: Props) {
  const [prices, setPrices] = useState<Record<string, number> | null>(null);
  const [loadedChannel, setLoadedChannel] = useState("");
  const initializedChannel = useRef("");
  const [profileEligible, setProfileEligible] = useState(false);
  const [routing, setRouting] = useState({
    account_linked: accountLinked,
    delivery_available: deliveryAvailable,
    eligible: true,
  });
  const [routingReady, setRoutingReady] = useState(side === "business");
  const [routingRetry, setRoutingRetry] = useState(0);
  const [ppl, setPpl] = useState(initialType || "");
  const [fee, setFee] = useState("");
  const [range, setRange] = useState<FeeRange>({ min: "", max: "" });
  const [idea, setIdea] = useState("");
  const [schedule, setSchedule] = useState("");
  const [consent, setConsent] = useState(false);
  const [consentNotice, setConsentNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  const [pending, setPending] = useState<Record<string, unknown> | null>(null);
  const attempt = useRef(crypto.randomUUID());
  const sending = useRef(false);
  const consentInput = useRef<HTMLInputElement>(null);
  const feeRange = useRef<FeeRangeActions>(null);
  const consentNoticeId = useId();
  const writingGuideId = useId();
  const protection = useFormProtection(
    `${side}:${channelId}:${advertiserId || inquiryId || ""}`,
    busy,
  );
  useEffect(() => {
    if (side !== "creator") return;
    const controller = new AbortController();
    setRoutingReady(false);
    void matchingApi<{ advertiser: Advertiser }>(
      `matching/advertisers/${advertiserId}/`,
      undefined,
      undefined,
      controller.signal,
    )
      .then(({ advertiser }) => {
        if (controller.signal.aborted) return;
        if (typeof advertiser.delivery_available !== "boolean")
          throw new Error("제안 경로를 확인하지 못했습니다. 다시 불러와 주세요.");
        setRouting({
          account_linked: advertiser.account_linked,
          delivery_available: advertiser.delivery_available,
          eligible: advertiser.eligible,
        });
        setRoutingReady(true);
      })
      .catch((e) => {
        if (!controller.signal.aborted) setError(e.message);
      });
    return () => controller.abort();
  }, [side, advertiserId, routingRetry, csrf]);
  useEffect(() => {
    const controller = new AbortController();
    const revalidating = initializedChannel.current === channelId;
    setPrices(null);
    setLoadedChannel("");
    setProfileEligible(false);
    if (!revalidating) setError("");
    const fetchPrices =
      side === "creator"
        ? matchingApi<{ profile: Collaboration }>(
            `matching/channels/${channelId}/profile/`,
            undefined,
            undefined,
            controller.signal,
          ).then((r) => ({ values: r.profile.prices, eligible: r.profile.eligible_for_pitch }))
        : matchingApi<{ creator: CreatorChannel }>(
            `business/creators/${channelId}/`,
            undefined,
            undefined,
            controller.signal,
          ).then((r) => ({
            values: Object.fromEntries(r.creator.prices.map((p) => [p.ppl_type, p.price])),
            eligible: true,
          }));
    void fetchPrices
      .then(({ values, eligible }) => {
        if (controller.signal.aborted) return;
        setPrices(values);
        setLoadedChannel(channelId);
        setProfileEligible(eligible);
        if (revalidating) return;
        initializedChannel.current = channelId;
        const code =
          initialType && values[initialType] ? initialType : Object.keys(values)[0] || "";
        setPpl(code);
        setFee(values[code] ? String(values[code]) : "");
        setRange({
          min: values[code] ? String(values[code]) : "",
          max: values[code] ? String(values[code]) : "",
        });
      })
      .catch((e) => {
        if (!controller.signal.aborted) setError(e.message);
      });
    return () => controller.abort();
  }, [side, channelId, initialType, retry, csrf]);
  const senderReady =
    side === "business" || (channelEligible !== false && profileEligible && !!channelName.trim());
  const ready =
    !!prices &&
    loadedChannel === channelId &&
    senderReady &&
    routingReady &&
    (side === "business" || routing.eligible);
  function choose(code: string) {
    setPpl(code);
    setFee(String(prices?.[code] || ""));
  }
  function requestConsent() {
    setConsentNotice("위의 전달 동의에 체크해 주세요.");
    consentInput.current?.focus({ preventScroll: true });
    consentInput.current?.scrollIntoView({ block: "nearest", behavior: "instant" });
  }
  async function submit(event: FormEvent) {
    event.preventDefault();
    if (sending.current || !ready) return;
    if (side === "creator" && !consent) {
      requestConsent();
      return;
    }
    let payload = pending;
    if (!payload) {
      const submittedRange = side === "business" ? feeRange.current?.validate() : range;
      if (!submittedRange) return;
      const invalid =
        side === "creator"
          ? validateApplicationInput({
              fee: Number(fee),
              pplType: ppl,
              idea,
              schedule,
              sharedFields: [],
            })
          : validateProposalInput({
              feeMin: submittedRange.min === "" ? NaN : Number(submittedRange.min),
              feeMax: submittedRange.max === "" ? null : Number(submittedRange.max),
              note: idea,
            });
      if (invalid || !ppl || !prices[ppl]) {
        setError(invalid || "PPL 유형을 확인해 주세요.");
        return;
      }
      payload =
        side === "creator"
          ? {
              channel_id: channelId,
              ppl_type: ppl,
              creator_fee: Number(fee),
              idea: idea.trim(),
              available_schedule: schedule.trim(),
              shared_fields: [],
              delivery_consent: true,
              expected_delivery_available: routing.delivery_available,
              client_key: attempt.current,
            }
          : {
              channel_id: channelId,
              ppl_type: ppl,
              proposed_fee_min: Number(submittedRange.min),
              proposed_fee_max: submittedRange.max === "" ? null : Number(submittedRange.max),
              business_note: idea.trim(),
              client_key: attempt.current,
            };
      setPending(payload);
    }
    sending.current = true;
    setBusy(true);
    setError("");
    try {
      const path = inquiryId
        ? `${side === "business" ? "business" : "matching"}/inquiries/${inquiryId}/convert/`
        : side === "creator"
          ? `matching/advertisers/${advertiserId}/pitch/`
          : "business/offers/propose/";
      const result = await matchingApi<{ offer?: Offer; thread?: ContactThread }>(
        path,
        csrf,
        payload,
      );
      const thread = result.thread || { kind: "offer", id: result.offer!.id };
      await onChanged(
        `${thread.kind}:${thread.id}`,
        inquiryId ? `inquiry:${inquiryId}` : undefined,
      ).catch(() => {});
      afterFormSaved(() => onOpenThread(`${thread.kind}:${thread.id}`));
    } catch (e) {
      setError((e as Error).message);
      if (
        side === "creator" &&
        e instanceof ApiError &&
        ["PROPOSAL_ROUTE_CHANGED", "VALIDATION_ERROR"].includes(e.code)
      ) {
        setConsent(false);
        setRoutingRetry((v) => v + 1);
      }
      if (side === "creator" && e instanceof ApiError && e.code === "VALIDATION_ERROR")
        setRetry((v) => v + 1);
      if (e instanceof ApiError && !["INTERNAL_ERROR", "NETWORK_ERROR"].includes(e.code))
        setPending(null);
    } finally {
      sending.current = false;
      setBusy(false);
    }
  }
  const sendButton = (
    <button
      className="button primary"
      type="submit"
      disabled={busy || !ready}
      aria-disabled={(side === "creator" && !consent) || undefined}
      aria-describedby={side === "creator" ? consentNoticeId : undefined}
      onClick={(event) => {
        if (side === "creator" && !consent) {
          event.preventDefault();
          requestConsent();
        }
      }}
    >
      {busy
        ? "접수 중…"
        : pending
          ? "전송 결과 다시 확인"
          : side === "creator"
            ? routing.delivery_available
              ? "광고주에게 제안 보내기"
              : "운영팀에 제안 접수"
            : "제안 보내기"}
    </button>
  );
  return (
    <div
      ref={protection.root}
      className={`proposal-form${side === "creator" ? " creator-proposal" : ""}`}
    >
      {protection.dialog}
      <form
        className="matching-form ph-no-capture"
        noValidate={side === "creator" && !consent}
        onSubmit={submit}
      >
        {side === "creator" && showSenderSummary ? (
          <p className="proposal-sender">
            제안 채널 <strong>{channelName}</strong>
          </p>
        ) : null}
        {side === "creator" && (channelEligible === false || (prices && !senderReady)) ? (
          <p className="notice" role="alert">
            이 채널은 현재 제안할 수 없습니다. 작성 내용을 확인한 뒤 닫고, 제안 가능한 채널을 선택해
            주세요.
          </p>
        ) : null}
        {side === "creator" && routingReady && !routing.eligible ? (
          <p className="notice" role="alert">
            기업 정보를 확인 중입니다. 확인이 완료된 뒤 제안할 수 있습니다.
          </p>
        ) : null}
        {error ? (
          <p className="notice" role="alert">
            {error}
            {!prices || !routingReady ? (
              <button
                className="inline-action"
                type="button"
                onClick={() => {
                  setError("");
                  if (!prices) setRetry((v) => v + 1);
                  if (!routingReady) setRoutingRetry((v) => v + 1);
                }}
              >
                다시 불러오기
              </button>
            ) : null}
          </p>
        ) : null}
        <fieldset disabled={busy || !!pending || !ready} className="form-section">
          {!prices && !error ? (
            <LoadingState label="협업 조건을 불러오고 있습니다…">
              <Placeholder className="skeleton-title" />
            </LoadingState>
          ) : null}
          <Select
            id={`proposal-type-${channelId}`}
            label="PPL 유형"
            value={ppl}
            onChange={choose}
            options={PPL_TYPES.filter((type) => prices?.[type.value])}
          />
          {side === "creator" ? (
            <ExactFeeInput
              id={`proposal-fee-${channelId}`}
              label="희망 보수"
              value={fee}
              onChange={setFee}
              hint="희망 보수를 원 단위로 입력해 주세요."
            />
          ) : (
            <FeeRangePicker
              label="제안 보수"
              value={range}
              onChange={setRange}
              required
              actionRef={feeRange}
            />
          )}
          <div className="proposal-full-width proposal-message">
            <label>
              {side === "creator" ? "콘텐츠 아이디어" : "제안 메시지"}
              <textarea
                aria-label={side === "creator" ? "콘텐츠 아이디어" : "제안 메시지"}
                aria-describedby={writingGuideId}
                required
                maxLength={5000}
                value={idea}
                onChange={(e) => setIdea(e.target.value)}
              />
            </label>
            <div className="proposal-writing-guide" id={writingGuideId}>
              <p>이 내용을 담으면 제안을 이해하기 쉬워요.</p>
              <ul>
                {(side === "creator"
                  ? [
                      "어떤 장면과 방식으로 제품을 소개할지",
                      "내 채널·시청자와 잘 맞는 이유",
                      "광고주에게 확인하고 싶은 조건",
                    ]
                  : [
                      "소개할 제품·서비스와 협업 목적",
                      "콘텐츠에 담고 싶은 핵심 내용",
                      "희망 일정과 제공 가능한 제품·자료",
                    ]
                ).map((hint) => (
                  <li key={hint}>{hint}</li>
                ))}
              </ul>
            </div>
          </div>
          {side === "creator" ? (
            <label className="proposal-full-width">
              가능 일정 (선택)
              <input
                maxLength={300}
                value={schedule}
                onChange={(e) => setSchedule(e.target.value)}
              />
            </label>
          ) : null}
        </fieldset>
        {side === "creator" ? (
          <div className="proposal-actions">
            <div className="proposal-delivery" role="status">
              <strong>
                {routing.delivery_available
                  ? `제안 수신: ${advertiserName || "선택한 기업"}의 연결된 광고주 계정`
                  : "제안 수신: Porturun 운영팀"}
              </strong>
              <p>
                {routing.delivery_available
                  ? "연결된 광고주 계정으로 제안을 전달합니다. 회신·협업은 보장되지 않습니다."
                  : routing.account_linked === false
                    ? UNLINKED_PROPOSAL_NOTICE
                    : `${advertiserName || "선택한 기업"}에 대한 제안을 운영팀이 접수·검토합니다. 접수는 기업 전달을 뜻하지 않으며 회신·협업을 보장하지 않습니다.`}
              </p>
            </div>
            <label className="consent">
              <input
                ref={consentInput}
                className="check"
                type="checkbox"
                required
                disabled={busy || !!pending || !ready}
                checked={consent}
                aria-describedby={consentNoticeId}
                onChange={(e) => {
                  setConsent(e.target.checked);
                  setConsentNotice("");
                }}
              />
              <span>{proposalDeliveryConsent(routing.delivery_available)}</span>
            </label>
            <p
              id={consentNoticeId}
              className="proposal-consent-notice small-muted"
              role="status"
              aria-live="polite"
            >
              {consentNotice ||
                (pending && !busy
                  ? "전송 결과를 확인하지 못했습니다. 같은 제안으로 다시 확인합니다."
                  : "")}
            </p>
            {sendButton}
          </div>
        ) : (
          <>
            {pending && !busy ? (
              <p className="small-muted">
                전송 결과를 확인하지 못했습니다. 같은 제안으로 다시 확인합니다.
              </p>
            ) : null}
            {sendButton}
          </>
        )}
      </form>
    </div>
  );
}
