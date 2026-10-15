"use client";

import { useState } from "react";
import { DisclosureSummary } from "./ui";
import type { Room } from "@/lib/matching-api";

export const LIVE_CHECKS = [
  { key: "paid_promotion", label: "유료 프로모션 표시" },
  { key: "description_tag", label: "더보기란 광고 표기" },
  { key: "pinned_comment", label: "고정댓글·링크" },
  { key: "link_works", label: "링크 정상 동작" },
];

export function BriefForm({
  initial,
  busy,
  onSubmit,
}: {
  initial?: Room["brief"];
  busy: boolean;
  onSubmit: (data: Record<string, unknown>) => void;
}) {
  const [keyPoints, setKeyPoints] = useState(initial?.key_points || "");
  const [required, setRequired] = useState(initial?.required || "");
  const [forbidden, setForbidden] = useState(initial?.forbidden || "");
  const [notes, setNotes] = useState(initial?.notes || "");
  return (
    <form
      className="room-form"
      onSubmit={(e) => {
        e.preventDefault();
        onSubmit({ key_points: keyPoints, required, forbidden, notes });
      }}
    >
      <p className="small-muted">상대가 제작에 바로 참고할 핵심 내용을 남겨 주세요.</p>
      <label className="full-width">
        소구 포인트·필수 메시지 (필수)
        <textarea
          required
          maxLength={3000}
          rows={3}
          value={keyPoints}
          onChange={(e) => setKeyPoints(e.target.value)}
          placeholder="영상에서 꼭 전달할 메시지와 강조할 포인트"
        />
      </label>
      <details className="room-optional-fields full-width">
        <DisclosureSummary>세부 안내 추가 (선택)</DisclosureSummary>
        <label className="full-width">
          필수 포함 요소 (선택)
          <textarea
            maxLength={2000}
            rows={2}
            value={required}
            onChange={(e) => setRequired(e.target.value)}
            placeholder="자막 표기, 제품 노출 방식, 링크·고정댓글 등"
          />
        </label>
        <label className="full-width">
          금지 표현 (선택)
          <textarea
            maxLength={2000}
            rows={2}
            value={forbidden}
            onChange={(e) => setForbidden(e.target.value)}
            placeholder="사용하면 안 되는 표현이나 비교 대상"
          />
        </label>
        <label className="full-width">
          일정·기타 안내 (선택)
          <textarea
            maxLength={2000}
            rows={2}
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
            placeholder="희망 게시일, 검수 일정 등"
          />
        </label>
      </details>
      <div className="form-actions sticky-form-actions">
        <button className="button primary" type="submit" disabled={busy || !keyPoints.trim()}>
          가이드 전달
        </button>
      </div>
    </form>
  );
}

export function SubmitForm({
  kind,
  busy,
  onSubmit,
}: {
  kind: "PLAN" | "DRAFT";
  busy: boolean;
  onSubmit: (data: Record<string, unknown>) => void;
}) {
  const [url, setUrl] = useState("");
  const [note, setNote] = useState("");
  const plan = kind === "PLAN";
  return (
    <form
      className="room-form"
      onSubmit={(e) => {
        e.preventDefault();
        onSubmit({ url, note });
      }}
    >
      <p className="small-muted">
        {plan
          ? "사전에 기획안을 함께 검토하기로 한 경우에만 제출하세요."
          : "상대가 확인할 수 있는 결과물 링크를 공유해 주세요."}
      </p>
      <label className="full-width">
        {plan ? "기획안 링크 (필수)" : "일부공개 영상 링크 (필수)"}
        <input
          type="url"
          required
          maxLength={500}
          value={url}
          onChange={(e) => setUrl(e.target.value)}
          placeholder={plan ? "문서·슬라이드 링크" : "https://youtu.be/…"}
        />
      </label>
      <label className="full-width">
        설명 (선택)
        <textarea
          maxLength={2000}
          rows={2}
          value={note}
          onChange={(e) => setNote(e.target.value)}
          placeholder={plan ? "콘셉트·소구 포인트·구성 요약" : "영상 구성이나 확인 포인트"}
        />
      </label>
      {plan ? null : (
        <p className="small-muted">
          일부공개(unlisted) 링크로 제출해 주세요. 공개 전 수정할 수 있는 마지막 단계입니다.
        </p>
      )}
      <div className="form-actions sticky-form-actions">
        <button className="button primary" type="submit" disabled={busy || !url.trim()}>
          {plan ? "기획안 제출" : "초안 제출"}
        </button>
      </div>
    </form>
  );
}

export function LiveForm({
  initial,
  busy,
  onSubmit,
}: {
  initial?: Room["publication"];
  busy: boolean;
  onSubmit: (data: Record<string, unknown>) => void;
}) {
  const [url, setUrl] = useState(initial?.url || "");
  const initialTime = initial?.published_at ? Date.parse(initial.published_at) : NaN;
  const initialPublishedAt = Number.isFinite(initialTime)
    ? new Date(initialTime + 9 * 60 * 60 * 1000).toISOString().slice(0, 16)
    : "";
  const [publishedAt, setPublishedAt] = useState(initialPublishedAt);
  return (
    <form
      className="room-form"
      onSubmit={(e) => {
        e.preventDefault();
        onSubmit({
          url,
          published_at:
            publishedAt === initialPublishedAt
              ? initial?.published_at || ""
              : publishedAt
                ? `${publishedAt}+09:00`
                : "",
        });
      }}
    >
      <p className="small-muted">실제로 공개한 콘텐츠 링크를 남겨 협업을 마무리하세요.</p>
      <label className="full-width">
        공개된 영상 URL (필수)
        <input
          type="url"
          required
          maxLength={500}
          value={url}
          onChange={(e) => setUrl(e.target.value)}
          placeholder="https://youtu.be/…"
        />
      </label>
      <details className="room-optional-fields full-width">
        <DisclosureSummary>게시 시각 추가 (선택)</DisclosureSummary>
        <label>
          게시 시각 (KST, 선택)
          <input
            type="datetime-local"
            value={publishedAt}
            onChange={(e) => setPublishedAt(e.target.value)}
          />
        </label>
      </details>
      <div className="form-actions sticky-form-actions">
        <button className="button primary" type="submit" disabled={busy || !url.trim()}>
          등록
        </button>
      </div>
    </form>
  );
}

export function VerifyForm({
  busy,
  onSubmit,
}: {
  busy: boolean;
  onSubmit: (data: Record<string, unknown>) => void;
}) {
  const [checks, setChecks] = useState<Record<string, boolean>>({});
  return (
    <form
      className="room-form"
      onSubmit={(e) => {
        e.preventDefault();
        onSubmit({ checks });
      }}
    >
      <p className="small-muted">
        영상을 열어 확인한 항목을 하나 이상 선택해 주세요. 확인하면 협업이 공개 단계로 기록됩니다.
      </p>
      {LIVE_CHECKS.map((check) => (
        <label className="check-field" key={check.key}>
          <input
            type="checkbox"
            checked={!!checks[check.key]}
            onChange={(e) => setChecks((prev) => ({ ...prev, [check.key]: e.target.checked }))}
          />{" "}
          {check.label}
        </label>
      ))}
      <div className="form-actions sticky-form-actions">
        <button
          className="button primary"
          type="submit"
          disabled={busy || !Object.values(checks).some(Boolean)}
        >
          확인 완료
        </button>
      </div>
    </form>
  );
}

export function SettleForm({
  busy,
  onSubmit,
}: {
  busy: boolean;
  onSubmit: (data: Record<string, unknown>) => void;
}) {
  const [amount, setAmount] = useState("");
  const [note, setNote] = useState("");
  const value = amount.trim() ? Number(amount.replace(/,/g, "")) : undefined;
  return (
    <form
      className="room-form"
      onSubmit={(e) => {
        e.preventDefault();
        if (value !== undefined && (!Number.isSafeInteger(value) || value <= 0)) return;
        onSubmit({ amount: value, note });
      }}
    >
      <p className="small-muted">실제 지급은 외부에서 진행되며, 여기서는 완료 사실만 기록합니다.</p>
      <label>
        지급액 (원, 선택)
        <input
          aria-invalid={value !== undefined && (!Number.isSafeInteger(value) || value <= 0)}
          aria-describedby="settlement-amount-hint"
          inputMode="numeric"
          maxLength={16}
          value={amount}
          onChange={(e) => setAmount(e.target.value.replace(/[^\d]/g, ""))}
          placeholder="1500000"
        />
        <span
          id="settlement-amount-hint"
          className={
            value !== undefined && (!Number.isSafeInteger(value) || value <= 0)
              ? "field-error"
              : "small-muted"
          }
        >
          지급액을 입력할 때는 1원 이상의 정수로 입력해 주세요.
        </span>
      </label>
      <label className="full-width">
        메모 (선택)
        <textarea
          maxLength={1000}
          rows={2}
          value={note}
          onChange={(e) => setNote(e.target.value)}
          placeholder="지급 방법·일자 등 확인에 필요한 메모"
        />
      </label>
      <div className="form-actions sticky-form-actions">
        <button className="button primary" type="submit" disabled={busy}>
          지급 완료 보고
        </button>
      </div>
    </form>
  );
}
