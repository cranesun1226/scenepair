"use client";

import { useRef, useState } from "react";
import { number, timestamp } from "@/lib/creator-api";
import { ageGroupLabel, countryLabel, genderLabel } from "@/lib/creator-labels";
import { matchingApi, type Offer, type Room } from "@/lib/matching-api";
import { PPL_TYPES, feeWonLabel } from "@/lib/matching-options";
import { creatorReputationLabel, validateTermsInput } from "@/lib/safety";
import { EXPIRING_OFFER_STATUSES, chatSectionKey } from "@/lib/thread-format";
import { CollabRoom } from "./collab-room";
import { EndingConfirmation } from "./ending-confirmation";
import { OfferFeeSummary } from "./offer-fee-summary";
import { ExactFeeInput } from "./fee-exact";
import { DisclosureSummary, Badge, Modal, Select } from "./ui";

export function creatorFeeSummary(offer: Offer): string | null {
  const fee = feeWonLabel(offer.creator_fee);
  if (!fee) return null;
  return offer.ppl_type_label ? `${offer.ppl_type_label} ${fee}` : fee;
}

const OFFER_TONES: Record<string, "neutral" | "success" | "warn" | "info"> = {
  APPLIED: "info",
  SENT: "warn",
  COUNTER: "warn",
  INTERESTED: "info",
  SELECTED: "info",
  CONFIRMED: "success",
  DECLINED: "neutral",
  WITHDRAWN: "neutral",
  EXPIRED: "neutral",
};
const EXPIRING_STATUSES = EXPIRING_OFFER_STATUSES;

function SharedStatistics({ offer }: { offer: Offer }) {
  const reports = offer.reports;
  const summary28 = reports.summary_28 || reports.summary;
  const summary90 = reports.summary_90;
  const demographics = reports.demographics_90 || reports.demographics;
  const countries = reports.countries_90 || reports.countries;
  if (!summary28 && !summary90 && !demographics && !countries) return null;
  return (
    <section className="offer-audience" aria-label="채널 성과와 시청자 구성">
      <h4>채널 성과와 시청자 구성</h4>
      {[
        { period: 28, report: summary28 },
        { period: 90, report: summary90 },
      ]
        .filter((item) => item.report)
        .map(({ period, report }) => (
          <div className="offer-stats" key={period}>
            <strong>최근 {period}일</strong>
            <span>조회 {number(report!.rows[0]?.views)}회</span>
            <span>유효 조회 {number(report!.rows[0]?.engagedViews)}회</span>
            <span>수집 {timestamp(report!.collected_at)}</span>
          </div>
        ))}
      {demographics ? (
        <div className="offer-audience-section">
          <h5>연령×성별 · {reports.demographics_90 ? "90일" : "28일"}</h5>
          <p>YouTube 로그인 시청자 비율 · 수집 {timestamp(demographics.collected_at)}</p>
          <div className="shared-rows">
            {demographics.rows.map((row, index) => (
              <div key={index}>
                <span>
                  {ageGroupLabel(String(row.ageGroup))} · {genderLabel(String(row.gender))}
                </span>
                <strong>{number(row.viewerPercentage, 1)}%</strong>
              </div>
            ))}
          </div>
        </div>
      ) : null}
      {countries ? (
        <div className="offer-audience-section">
          <h5>국가별 조회 · {reports.countries_90 ? "90일" : "28일"}</h5>
          <p>조회 횟수 · 수집 {timestamp(countries.collected_at)}</p>
          <div className="shared-rows">
            {countries.rows.map((row, index) => (
              <div key={index}>
                <span>{countryLabel(String(row.country))}</span>
                <strong>{number(row.views)}회</strong>
              </div>
            ))}
          </div>
        </div>
      ) : null}
    </section>
  );
}

export function OfferCard({
  offer,
  side,
  csrf,
  reload,
  setError,
  showRoom = true,
  compact = false,
}: {
  offer: Offer;
  side: "business" | "creator";
  csrf: string;
  reload: () => Promise<void>;
  setError: (error: string) => void;
  showRoom?: boolean;
  compact?: boolean;
}) {
  const [busy, setBusy] = useState(false);
  const acting = useRef(false);
  const [endingSaved, setEndingSaved] = useState(false);
  const [endingLocked, setEndingLocked] = useState(false);
  const [ending, setEnding] = useState<"withdraw" | "decline" | null>(null);
  const [endingError, setEndingError] = useState("");
  const [editing, setEditing] = useState(false);
  const [manageOpen, setManageOpen] = useState(false);
  const [proposing, setProposing] = useState(false);
  const [responding, setResponding] = useState(false);
  const responseTrigger = useRef<HTMLButtonElement>(null);
  const [formError, setFormError] = useState("");
  const [deliveryConsent, setDeliveryConsent] = useState(false);
  const [conditions, setConditions] = useState(offer.collaboration);
  const [termsFee, setTermsFee] = useState(
    String(offer.creator_fee ?? offer.proposed_fee_min ?? ""),
  );
  const [termsType, setTermsType] = useState(offer.ppl_type || "");
  const offeredTypes = PPL_TYPES.filter((type) => offer.available_ppl_types.includes(type.value));
  const [terms, setTerms] = useState(offer.final_terms);
  const [fee, setFee] = useState(offer.creator_fee ? String(offer.creator_fee) : "");
  const [pplType, setPplType] = useState(offer.ppl_type || "");
  const [idea, setIdea] = useState(offer.idea);
  const [schedule, setSchedule] = useState(offer.available_schedule);
  const prefix = side === "business" ? "business" : "matching";
  const expiresMs = offer.expires_at ? new Date(offer.expires_at).getTime() : Infinity;
  const expired = expiresMs <= Date.now();
  const daysLeft = Math.ceil((expiresMs - Date.now()) / 86_400_000);
  const active =
    !endingSaved &&
    !endingLocked &&
    chatSectionKey(offer) !== "history" &&
    offer.status !== "CONFIRMED";
  const applied = offer.status === "APPLIED";
  const pitched = offer.source === "CREATOR_PITCHED";
  const freshResponse =
    side === "creator" && !expired && active && ["SENT", "COUNTER"].includes(offer.status);
  const approved =
    side === "business" ? offer.business_approved_version : offer.creator_approved_version;
  const dateOf = (value: string | null) =>
    new Date(value || "").toLocaleDateString("ko-KR", {
      year: "numeric",
      month: "long",
      day: "numeric",
    });

  async function act(
    action: string,
    data: Record<string, unknown> = {},
    onError?: (message: string) => void,
  ) {
    if (acting.current) return;
    acting.current = true;
    const fail = onError || setError;
    const ended = action === "withdraw" || action === "decline";
    if (ended)
      window.dispatchEvent(
        new CustomEvent("porturun:room-reconciling", { detail: { id: offer.id, locked: true } }),
      );
    setBusy(true);
    setError("");
    try {
      await matchingApi(`${prefix}/offers/${offer.id}/action/`, csrf, { action, ...data });
      if (ended) {
        setEndingSaved(true);
        setEnding(null);
        window.dispatchEvent(new CustomEvent("porturun:room-ended", { detail: offer.id }));
      }
      setEditing(false);
      setProposing(false);
      setResponding(false);
      await reload().catch(() => {
        if (ended) setEndingLocked(true);
        setError(
          ended
            ? "협의는 종료했습니다. 최신 기록을 불러오지 못했습니다. 새로고침해 주세요."
            : "변경사항은 저장했습니다. 최신 상태를 보려면 새로고침해 주세요.",
        );
      });
    } catch (error) {
      fail((error as Error).message);
      if (ended) {
        setEndingLocked(true);
        await reconcileEnding();
      }
    } finally {
      acting.current = false;
      setBusy(false);
    }
  }

  async function reconcileEnding() {
    try {
      const [{ offer: latest }, { room: latestRoom }] = await Promise.all([
        matchingApi<{ offer: Offer }>(`${prefix}/offers/${offer.id}/`),
        matchingApi<{ room: Room }>(`${prefix}/offers/${offer.id}/room/?history=paged`),
      ]);
      if (chatSectionKey(latest) === "history") {
        setEndingSaved(true);
        setEnding(null);
        window.dispatchEvent(new CustomEvent("porturun:room-ended", { detail: offer.id }));
      }
      await reload();
      setEndingLocked(false);
      window.dispatchEvent(
        new CustomEvent("porturun:room-reconciling", {
          detail: { id: offer.id, locked: false, room: latestRoom },
        }),
      );
    } catch {
      setEndingLocked(true);
      setEndingError("처리 결과를 확인하지 못했습니다. 최신 상태를 다시 확인해 주세요.");
    }
  }

  function resetResponse() {
    setFee(offer.creator_fee ? String(offer.creator_fee) : "");
    setPplType(offer.ppl_type || "");
    setIdea(offer.idea);
    setSchedule(offer.available_schedule);
    setFormError("");
  }
  function closeResponse() {
    setResponding(false);
    setEditing(false);
    setFormError("");
  }
  const sharedFields = offer.shared_fields;

  const Conditions = compact ? "section" : "details";
  return (
    <article
      className={`matching-card offer-card ph-no-capture${compact ? " offer-card--compact" : ""}`}
    >
      {endingLocked && !ending ? (
        <p role="alert">
          최신 상태를 확인해야 합니다.{" "}
          <button
            type="button"
            className="inline-action"
            disabled={busy}
            onClick={() => void reconcileEnding()}
          >
            최신 상태 다시 확인
          </button>
        </p>
      ) : null}
      <div className="card-heading">
        <div>
          <p className="eyebrow">{offer.ppl_type_label}</p>
          <h3>
            {side === "business" ? offer.channel_title : offer.company_name}
            {offer.room?.unread ? (
              <span className="unread-badge" aria-label={`읽지 않은 메시지 ${offer.room.unread}개`}>
                {offer.room.unread > 9 ? "9+" : offer.room.unread}
              </span>
            ) : null}
          </h3>
        </div>
        <Badge
          tone={
            expired && EXPIRING_STATUSES.includes(offer.status)
              ? "warn"
              : OFFER_TONES[offer.status] || "neutral"
          }
        >
          {expired && EXPIRING_STATUSES.includes(offer.status)
            ? "응답 기한 만료"
            : offer.status_label}
        </Badge>
      </div>
      {offer.room && offer.status !== "INTERESTED" && (offer.room.open || offer.room.last_text) ? (
        <p className="room-summary-line">
          {offer.room.progress_label}
          {offer.room.last_text ? ` · ${offer.room.last_text}` : ""}
        </p>
      ) : null}
      {!compact && side === "creator" ? (
        <p className="small-muted">
          {offer.company_name}
          {pitched ? " · 인플루언서 역제안" : ""}
        </p>
      ) : !compact ? (
        <p className="small-muted">
          {applied
            ? pitched
              ? "인플루언서가 보낸 역제안입니다."
              : "인플루언서가 직접 지원한 후보입니다."
            : offer.status === "SENT" && offer.source === "BUSINESS_SOURCED"
              ? "인플루언서의 응답을 기다리는 직접 제안입니다."
              : "인플루언서가 참여 의향을 보인 후보입니다."}
        </p>
      ) : null}
      {side === "creator" && offer.member_ready && offer.status === "INTERESTED" ? (
        <p className="small-muted">
          광고주가 지원을 확인했습니다. 채팅방에서 조건을 직접 협의하세요.
        </p>
      ) : null}
      {side === "creator" && offer.source === "BUSINESS_SOURCED" && offer.status === "SENT" ? (
        <p className="small-muted">
          광고주가 직접 보낸 제안입니다. 조건을 확인하고 참여 의향을 알려주세요.
        </p>
      ) : null}
      <div className="offer-summary">
        <OfferFeeSummary offer={offer} />
        {EXPIRING_STATUSES.includes(offer.status) && offer.expires_at ? (
          <p>
            응답 기한{" "}
            <strong className={`d-day${expired || daysLeft <= 2 ? " urgent" : ""}`}>
              {expired ? "만료" : daysLeft <= 0 ? "오늘 마감" : `D-${daysLeft}`}
            </strong>{" "}
            <span className="small-muted">{dateOf(offer.expires_at)}</span>
          </p>
        ) : null}
      </div>
      <Conditions className="collaboration-details">
        {!compact ? <DisclosureSummary>개별 협업 조건</DisclosureSummary> : <h3>협업 내용</h3>}
        <dl className="detail-list">
          {[
            ["브랜드·제품", offer.collaboration.product_name],
            ["산출물·필수 메시지", offer.collaboration.deliverables],
            ["활용 권리", offer.collaboration.rights],
            ["수정 횟수", `${offer.collaboration.revisions}회`],
          ].map(([label, value]) => (
            <div key={label}>
              <dt>{label}</dt>
              <dd>{value || "협의"}</dd>
            </div>
          ))}
        </dl>
      </Conditions>
      {offer.operator_note ? (
        <p className="preserve-text">포투런 안내: {offer.operator_note}</p>
      ) : null}
      {side === "creator" && offer.source === "BUSINESS_SOURCED" && offer.business_note ? (
        <p className="preserve-text">광고주 제안 메시지: {offer.business_note}</p>
      ) : null}
      {side === "business" ? (
        <>
          {offer.status === "SENT" && offer.source === "BUSINESS_SOURCED" ? (
            <p className="preserve-text">제안 메시지: {offer.business_note}</p>
          ) : !compact || offer.status !== "CONFIRMED" ? (
            <>
              <p className="preserve-text">{offer.idea}</p>
              <p>가능 일정: {offer.available_schedule}</p>
            </>
          ) : null}
          {!compact && offer.creator_reputation ? (
            <p className="small-muted">{creatorReputationLabel(offer.creator_reputation)}</p>
          ) : null}
          {!compact ? (
            <details className="shared-statistics-details">
              <DisclosureSummary>채널 성과·시청자 자세히 보기</DisclosureSummary>
              <SharedStatistics offer={offer} />
            </details>
          ) : null}
          {!compact ? (
            offer.channel_youtube_id ? (
              <a
                href={`https://www.youtube.com/channel/${encodeURIComponent(offer.channel_youtube_id)}`}
                target="_blank"
                rel="noreferrer"
              >
                YouTube 채널 보기 ↗
              </a>
            ) : (
              <p className="small-muted">현재 채널 연결 정보를 확인할 수 없습니다.</p>
            )
          ) : null}
          {applied && active ? (
            <div className="form-actions offer-actions">
              <button
                className="button primary"
                disabled={busy || expired}
                onClick={() => void act("shortlist")}
              >
                숏리스트에 추가
              </button>
              <button
                className="button quiet"
                disabled={busy}
                onClick={() => {
                  setEndingError("");
                  setEnding("decline");
                }}
              >
                거절
              </button>
            </div>
          ) : null}
          {offer.status === "INTERESTED" && active ? (
            <div className="form-actions offer-actions">
              <button
                className="button primary"
                disabled={busy || expired}
                onClick={() => void act("select")}
              >
                이 후보와 협의 요청
              </button>
              {offer.source === "BUSINESS_SOURCED" ? (
                <button
                  className="button quiet"
                  disabled={busy}
                  onClick={() => {
                    setEndingError("");
                    setEnding("withdraw");
                  }}
                >
                  제안 철회
                </button>
              ) : null}
            </div>
          ) : null}
          {offer.status === "SENT" && offer.source === "BUSINESS_SOURCED" && active ? (
            <div className="form-actions offer-actions">
              <button
                className="button quiet"
                disabled={busy || expired}
                onClick={() => {
                  setEndingError("");
                  setEnding("withdraw");
                }}
              >
                제안 철회
              </button>
            </div>
          ) : null}
        </>
      ) : null}
      {side === "creator" && ["INTERESTED", "APPLIED"].includes(offer.status) && !editing ? (
        <section className="response-summary">
          <h4>{applied ? (pitched ? "보낸 역제안" : "보낸 제안") : "보낸 응답"}</h4>
          <dl className="detail-list">
            {[
              ["PPL 유형", offer.ppl_type_label || "협의"],
              ["희망 보수", feeWonLabel(offer.creator_fee) || "협의"],
              ["콘텐츠 아이디어·조건", offer.idea],
              ["가능 일정", offer.available_schedule],
            ].map(([label, value]) => (
              <div key={label}>
                <dt>{label}</dt>
                <dd className="preserve-text">{value}</dd>
              </div>
            ))}
          </dl>
          {active && !expired ? (
            <div className="form-actions offer-actions">
              <button
                ref={responseTrigger}
                className="button quiet"
                disabled={busy}
                onClick={(event) => {
                  event.currentTarget.focus({ preventScroll: true });
                  resetResponse();
                  setEditing(true);
                }}
              >
                {applied ? (pitched ? "역제안 수정" : "제안 수정") : "응답 수정"}
              </button>
              {applied ? (
                <button
                  className="button quiet"
                  disabled={busy}
                  onClick={() => {
                    setEndingError("");
                    setEnding("withdraw");
                  }}
                >
                  {pitched ? "역제안 철회" : "제안 철회"}
                </button>
              ) : null}
            </div>
          ) : null}
        </section>
      ) : null}
      {freshResponse ? (
        <div className="form-actions offer-actions">
          <button
            ref={responseTrigger}
            className="button primary"
            disabled={busy}
            onClick={(event) => {
              event.currentTarget.focus({ preventScroll: true });
              resetResponse();
              setResponding(true);
            }}
          >
            참여 조건 입력
          </button>
          <button
            className="button quiet"
            disabled={busy}
            onClick={() => {
              setEndingError("");
              setEnding("decline");
            }}
          >
            거절
          </button>
        </div>
      ) : null}
      {ending ? (
        <EndingConfirmation
          action={ending === "decline" ? "거절" : pitched ? "역제안 철회" : "제안 철회"}
          target={[
            side === "creator" ? offer.company_name : offer.channel_title,
            offer.collaboration.product_name,
            side === "creator" ? offer.channel_title : "",
          ]
            .filter(Boolean)
            .join(" · ")}
          busy={busy}
          error={endingError}
          onCancel={() => setEnding(null)}
          onConfirm={() => void act(ending, {}, setEndingError)}
          confirmDisabled={endingLocked}
          onRetry={endingLocked ? () => void reconcileEnding() : undefined}
        />
      ) : null}
      {responding || editing ? (
        <Modal
          variant={compact ? "center" : "task"}
          busy={busy}
          title={
            applied
              ? pitched
                ? "역제안 수정"
                : "제안 수정"
              : offer.status === "INTERESTED"
                ? "응답 수정"
                : "참여 조건"
          }
          onClose={closeResponse}
          returnFocus={() => responseTrigger.current}
        >
          {formError ? (
            <div role="alert" className="notice">
              {formError}
            </div>
          ) : null}
          <form
            className="matching-form response-form"
            onSubmit={(event) => {
              event.preventDefault();
              setFormError("");
              void act(
                applied ? "update_application" : "interested",
                {
                  creator_fee: fee === "" ? null : Number(fee),
                  ppl_type: pplType,
                  idea,
                  available_schedule: schedule,
                  shared_fields: sharedFields,
                  delivery_consent: deliveryConsent,
                },
                setFormError,
              );
            }}
          >
            <Select
              id="response-ppl-type"
              label="PPL 유형"
              value={pplType}
              disabled={busy}
              onChange={setPplType}
              options={offeredTypes}
            />
            <ExactFeeInput label="희망 보수 확정가" value={fee} onChange={setFee} disabled={busy} />
            <label>
              콘텐츠 아이디어·조건
              <textarea
                required
                maxLength={5000}
                value={idea}
                onChange={(e) => setIdea(e.target.value)}
              />
            </label>
            <label>
              가능 일정 (선택)
              <input
                maxLength={300}
                value={schedule}
                onChange={(e) => setSchedule(e.target.value)}
              />
            </label>

            {applied ? (
              <label className="consent">
                <input
                  type="checkbox"
                  className="check"
                  required
                  checked={deliveryConsent}
                  onChange={(e) => setDeliveryConsent(e.target.checked)}
                />
                <span>수정한 제안과 공개 채널 정보를 기업에 전달하는 데 동의합니다.</span>
              </label>
            ) : null}
            <div className="form-actions offer-actions">
              <button className="button primary" disabled={busy} type="submit">
                {applied
                  ? pitched
                    ? "수정한 역제안 전달"
                    : "수정한 제안 전달"
                  : offer.status === "INTERESTED"
                    ? "수정한 응답 전달"
                    : "참여 의향 전달"}
              </button>
              {applied || offer.member_ready ? null : (
                <button
                  className="button quiet"
                  type="button"
                  disabled={busy || !fee || !pplType || !idea}
                  onClick={() => {
                    setFormError("");
                    void act(
                      "counter",
                      {
                        creator_fee: fee === "" ? null : Number(fee),
                        ppl_type: pplType,
                        idea,
                        available_schedule: schedule,
                        shared_fields: [],
                      },
                      setFormError,
                    );
                  }}
                >
                  조건 조율 요청
                </button>
              )}
            </div>
          </form>
        </Modal>
      ) : null}
      {offer.final_terms ? (
        <section className="final-terms">
          <h4>최종 거래 조건 · 버전 {offer.terms_version}</h4>
          <div className="terms-approvals">
            <Badge
              tone={
                offer.terms_version > 0 && offer.business_approved_version === offer.terms_version
                  ? "success"
                  : "neutral"
              }
            >
              광고주{" "}
              {offer.terms_version > 0 && offer.business_approved_version === offer.terms_version
                ? "승인 완료"
                : "확인 대기"}
            </Badge>
            <Badge
              tone={
                offer.terms_version > 0 && offer.creator_approved_version === offer.terms_version
                  ? "success"
                  : "neutral"
              }
            >
              인플루언서{" "}
              {offer.terms_version > 0 && offer.creator_approved_version === offer.terms_version
                ? "승인 완료"
                : "확인 대기"}
            </Badge>
          </div>
          <p className="preserve-text">{offer.final_terms}</p>
          <details className="room-optional-fields">
            <DisclosureSummary>계약·광고 표시 안내</DisclosureSummary>
            <p className="small-muted">
              광고 협업 보수·계약은 당사자가 별도로 정합니다. 포투런의 채널 이용권은 별도
              유료상품입니다. 미성년자의 실제 광고계약에는 법정대리인 동의가 필요할 수 있습니다.
              유료광고·제품 제공 표시와 콘텐츠 이용 권한을 확인해 주세요. 양쪽이 같은 버전을
              승인해야 조건이 확정됩니다.
            </p>
          </details>
          {offer.status === "SELECTED" && active ? (
            <button
              className="button primary"
              disabled={busy || !offer.member_ready || approved === offer.terms_version}
              onClick={() => void act("approve_terms", { terms_version: offer.terms_version })}
            >
              {approved === offer.terms_version ? "승인 완료 · 상대방 확인 대기" : "최종 조건 승인"}
            </button>
          ) : null}
        </section>
      ) : null}
      {offer.status === "SELECTED" && active && offer.member_ready ? (
        <>
          <div className="form-actions offer-actions">
            <button
              className="button quiet"
              disabled={busy}
              onClick={(event) => {
                event.currentTarget.focus({ preventScroll: true });
                setTerms(offer.final_terms);
                setConditions(offer.collaboration);
                setTermsFee(String(offer.creator_fee ?? offer.proposed_fee_min ?? ""));
                setTermsType(offer.ppl_type || "");
                setFormError("");
                setProposing(true);
              }}
            >
              {offer.final_terms ? "조건 다시 제안" : "조건 제안하기"}
            </button>
          </div>
          {proposing ? (
            <Modal
              variant={compact ? "center" : "task"}
              busy={busy}
              title={offer.final_terms ? "최종 조건 다시 제안" : "최종 조건 제안"}
              onClose={() => {
                setProposing(false);
                setFormError("");
              }}
            >
              {formError ? (
                <div role="alert" className="notice">
                  {formError}
                </div>
              ) : null}
              <form
                className="matching-form terms-form"
                onSubmit={(event) => {
                  event.preventDefault();
                  const invalid = validateTermsInput(terms);
                  if (invalid) {
                    setFormError(invalid);
                    return;
                  }
                  setFormError("");
                  void act(
                    "propose_terms",
                    {
                      final_terms: terms.trim(),
                      ...conditions,
                      ppl_type: termsType,
                      creator_fee: termsFee === "" ? null : Number(termsFee),
                      proposed_fee_min: Number(termsFee || 0),
                      proposed_fee_max: termsFee === "" ? null : Number(termsFee),
                    },
                    setFormError,
                  );
                }}
              >
                <Select
                  id="terms-ppl-type"
                  label="PPL 유형"
                  value={termsType}
                  disabled={busy}
                  onChange={setTermsType}
                  options={offeredTypes}
                />
                <ExactFeeInput
                  label="협의 보수"
                  value={termsFee}
                  onChange={setTermsFee}
                  disabled={busy}
                />
                <label>
                  브랜드·제품
                  <input
                    maxLength={120}
                    value={conditions.product_name}
                    onChange={(e) => setConditions({ ...conditions, product_name: e.target.value })}
                  />
                </label>
                <label>
                  제품 사이트
                  <input
                    type="url"
                    maxLength={200}
                    value={conditions.product_url}
                    onChange={(e) => setConditions({ ...conditions, product_url: e.target.value })}
                  />
                </label>
                <label>
                  산출물·필수 메시지
                  <textarea
                    maxLength={5000}
                    value={conditions.deliverables}
                    onChange={(e) => setConditions({ ...conditions, deliverables: e.target.value })}
                  />
                </label>
                <label>
                  활용 권리
                  <textarea
                    maxLength={3000}
                    value={conditions.rights}
                    onChange={(e) => setConditions({ ...conditions, rights: e.target.value })}
                  />
                </label>
                <label>
                  수정 횟수
                  <input
                    type="number"
                    min={0}
                    max={20}
                    required
                    value={conditions.revisions}
                    onChange={(e) =>
                      setConditions({ ...conditions, revisions: Number(e.target.value) })
                    }
                  />
                </label>
                <label className="full-width">
                  거래 조건
                  <textarea
                    required
                    maxLength={5000}
                    rows={4}
                    value={terms}
                    onChange={(e) => setTerms(e.target.value)}
                    placeholder="보수·일정·산출물·수정 범위 등 합의할 조건"
                  />
                </label>
                <p className="small-muted">제안하면 버전이 올라가고 양쪽 승인이 초기화됩니다.</p>
                <div className="form-actions offer-actions">
                  <button className="button primary" disabled={busy} type="submit">
                    제안하기
                  </button>
                </div>
              </form>
            </Modal>
          ) : null}
        </>
      ) : null}
      {["INTERESTED", "SELECTED", "CONFIRMED"].includes(offer.status)
        ? (() => {
            const manage = (
              <>
                {showRoom ? (
                  <CollabRoom offer={offer} side={side} csrf={csrf} onChanged={reload} />
                ) : null}
                {["SELECTED", "CONFIRMED"].includes(offer.status) ? (
                  <section className="contact-sharing" data-form-autosave>
                    <label className="consent">
                      <input
                        type="checkbox"
                        className="check"
                        checked={offer.contact_consent}
                        disabled={busy || chatSectionKey(offer) === "history"}
                        onChange={(e) => void act("contact", { consent: e.target.checked })}
                      />
                      <span>이메일 공유 동의 · 양측 동의 후 공개</span>
                    </label>
                    {offer.contacts ? (
                      <p className="preserve-text ph-no-capture">
                        광고주: {offer.contacts.business}
                        <br />
                        인플루언서: {offer.contacts.creator}
                      </p>
                    ) : null}
                  </section>
                ) : null}
              </>
            );
            return offer.status === "INTERESTED" ? (
              <details
                className="offer-manage"
                onToggle={(e) => {
                  if ((e.target as HTMLDetailsElement).open) setManageOpen(true);
                }}
              >
                <DisclosureSummary>
                  협의 관리{offer.room?.unread ? ` · 새 메시지 ${offer.room.unread}개` : ""}
                </DisclosureSummary>
                {manageOpen ? manage : null}
              </details>
            ) : (
              manage
            );
          })()
        : null}
    </article>
  );
}
