"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { ApiError } from "@/lib/creator-api";
import { matchingApi, type Offer, type Room, type SchedulePlan } from "@/lib/matching-api";
import {
  SCHEDULE_ROWS,
  SCHEDULE_ACTORS,
  monthDays,
  moveMonth,
  planVersion,
  scheduleDateLabel,
  scheduleDay,
  scheduleStatus,
} from "@/lib/schedule-display";
import { validateScheduleInput } from "@/lib/safety";
import { Modal } from "./ui";

const STATUS_LABELS = {
  completed: "완료 기록",
  overdue: "기한 경과",
  scheduled: "예정",
  undated: "기한 미정",
};
function ScheduleAgenda({
  plan,
  room,
  pending = false,
  previous,
}: {
  plan: SchedulePlan;
  room?: Room;
  pending?: boolean;
  previous?: SchedulePlan | null;
}) {
  return (
    <ol className="schedule-agenda">
      {SCHEDULE_ROWS.map((row) => {
        const value = plan[row.key];
        const status = pending ? "pending" : scheduleStatus(row.key, value, room);
        const changed = Boolean(previous && value !== previous[row.key]);
        return (
          <li key={row.key} className={`schedule-event schedule-event--${status}`}>
            <span className="schedule-event-dot" aria-hidden="true" />
            <div>
              <div className="schedule-event-heading">
                <strong>{row.label}</strong>
                <span>
                  {pending ? "확인 대기" : STATUS_LABELS[status as keyof typeof STATUS_LABELS]}
                </span>
              </div>
              <small>
                {SCHEDULE_ACTORS[row.actor]}
                {changed ? " · 변경" : ""}
              </small>
              <time dateTime={value || undefined}>{scheduleDateLabel(value)}</time>
              {changed ? <small>기존: {scheduleDateLabel(previous![row.key])}</small> : null}
            </div>
          </li>
        );
      })}
    </ol>
  );
}
function ScheduleCalendar({
  effective,
  pending,
  room,
}: {
  effective: SchedulePlan | null;
  pending: SchedulePlan | null;
  room?: Room;
}) {
  const today = scheduleDay(new Date().toISOString());
  const [month, setMonth] = useState(today.slice(0, 7));
  const [selected, setSelected] = useState(today);
  const entries = [effective, pending].flatMap((plan) =>
    plan
      ? SCHEDULE_ROWS.filter((row) => plan[row.key]).map((row) => ({
          ...row,
          value: plan[row.key]!,
          pending: plan === pending,
        }))
      : [],
  );
  const selectedEntries = entries.filter((entry) => scheduleDay(entry.value) === selected);
  function change(delta: number) {
    const next = moveMonth(month, delta);
    setMonth(next);
    setSelected(`${next}-01`);
  }
  return (
    <div className="schedule-calendar" data-form-navigation>
      <div className="schedule-month">
        <button
          type="button"
          className="chat-icon-button"
          aria-label="이전 달"
          onClick={() => change(-1)}
        >
          ‹
        </button>
        <strong aria-live="polite">{month.replace("-", "년 ")}월</strong>
        <button
          type="button"
          className="chat-icon-button"
          aria-label="다음 달"
          onClick={() => change(1)}
        >
          ›
        </button>
        <button
          type="button"
          className="inline-action"
          onClick={() => {
            setMonth(today.slice(0, 7));
            setSelected(today);
          }}
        >
          오늘
        </button>
      </div>
      <div className="schedule-month-grid">
        {["일", "월", "화", "수", "목", "금", "토"].map((day) => (
          <span key={day} className="schedule-weekday">
            {day}
          </span>
        ))}
        {monthDays(month).map((day) => {
          const dayEntries = entries.filter((entry) => scheduleDay(entry.value) === day);
          return (
            <button
              type="button"
              key={day}
              className={`schedule-day${day.slice(0, 7) === month ? "" : " outside"}`}
              aria-label={`${day} · 확정 ${dayEntries.filter((e) => !e.pending).length}건 · 확인 대기 ${dayEntries.filter((e) => e.pending).length}건`}
              aria-pressed={selected === day}
              aria-current={day === today ? "date" : undefined}
              onClick={() => {
                setSelected(day);
                setMonth(day.slice(0, 7));
              }}
            >
              <span>{Number(day.slice(8))}</span>
              <span className="schedule-day-markers">
                {dayEntries.some((e) => !e.pending) ? <i className="effective" /> : null}
                {dayEntries.some((e) => e.pending) ? <i className="pending" /> : null}
              </span>
            </button>
          );
        })}
      </div>
      <p className="schedule-legend">
        <span>
          <i className="effective" />
          확정 일정
        </span>
        <span>
          <i className="pending" />
          확인 대기안
        </span>
      </p>
      <div className="schedule-selected" aria-live="polite">
        <strong>{selected.replaceAll("-", ".")}</strong>
        {selectedEntries.length ? (
          selectedEntries.map((entry) => (
            <p key={`${entry.key}:${entry.pending}`}>
              <b>{entry.label}</b>
              <span>
                {entry.pending
                  ? "확인 대기"
                  : STATUS_LABELS[scheduleStatus(entry.key, entry.value, room)]}
              </span>
              <small>{scheduleDateLabel(entry.value)}</small>
            </p>
          ))
        ) : (
          <p className="small-muted">등록된 일정이 없습니다.</p>
        )}
      </div>
    </div>
  );
}

export function SchedulePanel({
  offer,
  side,
  room,
  csrf,
  onChanged,
  onError,
  revealRequest = 0,
}: {
  offer: Offer;
  side: "business" | "creator";
  room?: Room;
  csrf: string;
  onChanged: () => Promise<void>;
  onError: (value: string) => void;
  revealRequest?: number;
}) {
  const [busy, setBusy] = useState(false);
  const inFlight = useRef(false);
  const [proposing, setProposing] = useState(false);
  const [baseVersion, setBaseVersion] = useState(0);
  const [view, setView] = useState({ mode: "agenda", request: revealRequest });
  const [formError, setFormError] = useState("");
  const [ackError, setAckError] = useState("");
  const [dateError, setDateError] = useState("");
  const [dates, setDates] = useState<Record<string, string>>({});
  const [note, setNote] = useState("");
  const [dateOnlySource, setDateOnlySource] = useState<Record<string, string>>({});
  const [accessReset, setAccessReset] = useState(false);
  const [reviewedPlan, setReviewedPlan] = useState("");
  const pendingPanelRef = useRef<HTMLDetailsElement>(null);
  const approvalButton = useRef<HTMLButtonElement>(null);
  const approvalOrigin = useRef<HTMLButtonElement | null>(null);
  const approvalFeedback = useRef<HTMLParagraphElement>(null);
  const revealedRequest = useRef(0);
  useEffect(() => {
    const clear = () => setAccessReset(true);
    window.addEventListener("porturun:access-reset", clear);
    return () => window.removeEventListener("porturun:access-reset", clear);
  }, []);
  const pending = offer.schedule_pending;
  const effective = offer.schedule_effective;
  useEffect(() => {
    setAckError("");
  }, [pending?.version]);
  const version = planVersion(pending, effective);
  const stale = proposing && baseVersion !== version;
  const prefix = side === "business" ? "business" : "matching";
  const canPropose =
    !accessReset &&
    !offer.closed_at &&
    offer.member_ready &&
    ["SELECTED", "CONFIRMED"].includes(offer.status);
  const needsApproval = Boolean(pending && !pending.mine_approved && canPropose);
  const pendingKey = pending ? `${offer.id}:${pending.version}` : "";
  const reviewing = needsApproval || Boolean(pendingKey && reviewedPlan === pendingKey);
  const mode = reviewing && view.request !== revealRequest ? "agenda" : view.mode;
  const setMode = (mode: string) => setView({ mode, request: revealRequest });
  useEffect(() => {
    if (!revealRequest || revealedRequest.current === revealRequest) return;
    if (!needsApproval) return;
    if (pendingPanelRef.current) pendingPanelRef.current.open = true;
    const frame = requestAnimationFrame(() => {
      const button = approvalButton.current;
      if (!button?.isConnected) return;
      revealedRequest.current = revealRequest;
      button.focus({ preventScroll: true });
      const host = button.closest<HTMLElement>(".chat-tool-body");
      if (!host) return;
      const target = button.getBoundingClientRect();
      const bounds = host.getBoundingClientRect();
      if (target.top < bounds.top || target.bottom > bounds.bottom)
        host.scrollTop += target.bottom - bounds.bottom + 16;
    });
    return () => cancelAnimationFrame(frame);
  }, [revealRequest, needsApproval, mode]);
  useEffect(() => {
    if (!pending?.mine_approved || !reviewing || !approvalOrigin.current) return;
    const frame = requestAnimationFrame(() => {
      const origin = approvalOrigin.current;
      const feedback = approvalFeedback.current;
      if (!feedback) return;
      approvalOrigin.current = null;
      if (
        document.activeElement === origin ||
        (document.activeElement === document.body && !origin?.isConnected)
      )
        feedback.focus({ preventScroll: true });
    });
    return () => cancelAnimationFrame(frame);
  }, [pending?.mine_approved, pendingKey, reviewing]);
  async function reloadAfterError(error: unknown) {
    if (error instanceof ApiError && error.code === "VALIDATION_ERROR")
      await onChanged().catch(() => {});
  }
  async function approve() {
    if (!pending || inFlight.current || !canPropose || pending.mine_approved) return;
    inFlight.current = true;
    setReviewedPlan(pendingKey);
    approvalOrigin.current = approvalButton.current;
    setBusy(true);
    onError("");
    setAckError("");
    try {
      await matchingApi(`${prefix}/offers/${offer.id}/schedule/ack/`, csrf, {
        version: pending.version,
      });
      await onChanged();
    } catch (error) {
      setAckError((error as Error).message);
      await reloadAfterError(error);
    } finally {
      inFlight.current = false;
      setBusy(false);
    }
  }
  async function propose(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (inFlight.current || !canPropose || stale) return;
    if (Object.keys(dateOnlySource).some((key) => !dates[key])) {
      setFormError(
        "날짜만 있는 기존 기한은 시각을 지정해야 변경할 수 있습니다. 기존 일정은 그대로 유지됩니다.",
      );
      return;
    }
    const invalid = validateScheduleInput(dates);
    if (invalid) {
      const picked = SCHEDULE_ROWS.filter((row) => dates[row.key]);
      const offending = picked.find(
        (row, index) =>
          !Number.isFinite(Date.parse(dates[row.key])) ||
          (index > 0 && Date.parse(dates[row.key]) < Date.parse(dates[picked[index - 1].key])),
      );
      setDateError(offending?.key || SCHEDULE_ROWS[0].key);
      setFormError(invalid);
      const form = event.currentTarget;
      requestAnimationFrame(() =>
        form.querySelector<HTMLInputElement>('[aria-invalid="true"]')?.focus(),
      );
      return;
    }
    setDateError("");
    if (version && !note.trim()) {
      setFormError("일정 변경 사유를 입력해 주세요.");
      return;
    }
    inFlight.current = true;
    setBusy(true);
    setFormError("");
    try {
      await matchingApi(`${prefix}/offers/${offer.id}/schedule/propose/`, csrf, {
        ...Object.fromEntries(
          Object.entries(dates).map(([key, value]) => [key, value ? `${value}+09:00` : ""]),
        ),
        note: note.trim(),
        base_version: baseVersion,
      });
      setDates({});
      setNote("");
      setProposing(false);
      await onChanged().catch((error) =>
        onError(
          `일정안이 접수되었습니다. 최신 일정을 다시 불러와 주세요. ${(error as Error).message}`,
        ),
      );
    } catch (error) {
      setFormError((error as Error).message);
      await reloadAfterError(error);
    } finally {
      inFlight.current = false;
      setBusy(false);
    }
  }
  function openProposal() {
    const source = pending || effective;
    setDateOnlySource(
      Object.fromEntries(
        SCHEDULE_ROWS.filter((row) => /^\d{4}-\d{2}-\d{2}$/.test(source?.[row.key] || "")).map(
          (row) => [row.key, source![row.key]!],
        ),
      ),
    );
    setBaseVersion(version);
    setDates(
      Object.fromEntries(
        SCHEDULE_ROWS.map((row) => {
          const value = source?.[row.key];
          const time = value && !/^\d{4}-\d{2}-\d{2}$/.test(value) ? Date.parse(value) : NaN;
          return [
            row.key,
            Number.isFinite(time) ? new Date(time + 9 * 3600000).toISOString().slice(0, 16) : "",
          ];
        }),
      ),
    );
    setNote("");
    setFormError("");
    setDateError("");
    setProposing(true);
  }
  const pendingPanel = pending ? (
    <details ref={pendingPanelRef} className="schedule-proposal" open={reviewing || !effective}>
      <summary>확인 대기안 v{pending.version}</summary>
      <p className="small-muted">기존 확정 일정은 양측 확인 전까지 유지됩니다.</p>
      {pending.note ? <p>{pending.note}</p> : null}
      <p className="small-muted">
        광고주 {pending.business_approved ? "확인 완료" : "확인 대기"} · 인플루언서{" "}
        {pending.creator_approved ? "확인 완료" : "확인 대기"}
      </p>
      {mode === "agenda" ? <ScheduleAgenda plan={pending} previous={effective} pending /> : null}
      {ackError ? (
        <p className="notice" role="alert">
          {ackError}
        </p>
      ) : null}
      {pending.mine_approved ? (
        <p ref={approvalFeedback} className="small-muted" role="status" tabIndex={-1}>
          내 확인 완료 · 상대방 확인을 기다립니다.
        </p>
      ) : (
        <button
          ref={approvalButton}
          type="button"
          className="button primary"
          disabled={busy || !canPropose}
          onClick={() => void approve()}
        >
          일정안 v{pending.version} 확인
        </button>
      )}
    </details>
  ) : null;
  return (
    <section className="workspace-context-section collaboration-schedule">
      <p className="small-muted">한국 시간(KST) · 양측 확인 후 기한이 확정됩니다.</p>
      {reviewing ? pendingPanel : null}
      <div className="schedule-view-toggle" data-form-navigation aria-label="일정 보기">
        <button type="button" aria-pressed={mode === "agenda"} onClick={() => setMode("agenda")}>
          타임라인
        </button>
        <button
          type="button"
          aria-pressed={mode === "calendar"}
          onClick={() => setMode("calendar")}
        >
          월 달력
        </button>
      </div>
      {mode === "calendar" ? (
        <ScheduleCalendar effective={effective} pending={pending} room={room} />
      ) : effective ? (
        <div className="schedule-effective">
          <h4>확정 일정 v{effective.version}</h4>
          <ScheduleAgenda plan={effective} room={room} />
        </div>
      ) : (
        <p className="small-muted">아직 확정된 일정이 없습니다.</p>
      )}
      {!reviewing ? pendingPanel : null}
      {!effective && !pending ? (
        <p className="small-muted">단계별 기한을 제안해 함께 확인하세요.</p>
      ) : null}
      {canPropose ? (
        <button type="button" className="button quiet" disabled={busy} onClick={openProposal}>
          새 일정안 제안
        </button>
      ) : null}
      {proposing ? (
        <Modal
          busy={busy}
          title="새 일정안 제안"
          onClose={() => {
            setProposing(false);
            setFormError("");
          }}
        >
          <p className="small-muted">한국 시간(KST) 기준으로 입력합니다.</p>
          <form className="matching-form schedule-form" onSubmit={propose}>
            {SCHEDULE_ROWS.map((row) => (
              <label key={row.key}>
                {row.label}
                {dateOnlySource[row.key] ? (
                  <small>
                    기존 {scheduleDateLabel(dateOnlySource[row.key])} · 변경할 시각을 지정해 주세요.
                  </small>
                ) : null}
                <input
                  type="datetime-local"
                  aria-invalid={dateError === row.key}
                  aria-describedby={dateError === row.key ? `schedule-error-${row.key}` : undefined}
                  value={dates[row.key] || ""}
                  onChange={(e) => {
                    setDateError("");
                    setDates((previous) => ({ ...previous, [row.key]: e.target.value }));
                  }}
                />
                {dateError === row.key ? (
                  <span className="field-error" id={`schedule-error-${row.key}`}>
                    {formError}
                  </span>
                ) : null}
              </label>
            ))}
            <label className="full-width">
              변경 사유{version ? " (필수)" : " (선택)"}
              <input
                required={Boolean(version)}
                maxLength={300}
                value={note}
                onChange={(e) => setNote(e.target.value)}
                placeholder="일정을 조정하는 이유"
              />
            </label>
            {stale || !canPropose ? (
              <p className="notice full-width" role="alert">
                {stale
                  ? "일정 버전이 변경되었습니다. 작성 내용은 유지됩니다. 창을 닫고 최신 일정으로 다시 제안해 주세요."
                  : "현재 협업의 일정 변경 권한을 다시 확인해 주세요. 작성 내용은 유지됩니다."}
              </p>
            ) : formError ? (
              <p className="notice full-width" role="alert">
                {formError}
              </p>
            ) : null}
            <div className="form-actions">
              <button
                type="submit"
                className="button primary"
                disabled={busy || stale || !canPropose}
              >
                일정안 제안
              </button>
            </div>
          </form>
        </Modal>
      ) : null}
    </section>
  );
}
