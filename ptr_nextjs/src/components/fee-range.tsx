"use client";

import { useEffect, useId, useState } from "react";

export type FeeRange = { min: string; max: string };

export function FeeRangePicker({
  label,
  value,
  onChange,
  disabled,
  resetLabel,
  live = false,
}: {
  label: string;
  value: FeeRange;
  onChange: (range: FeeRange) => void;
  disabled?: boolean;
  resetLabel?: string;
  live?: boolean;
}) {
  const [draft, setDraft] = useState(value);
  const [error, setError] = useState("");
  const id = useId();
  useEffect(() => {
    setDraft(value);
    setError("");
  }, [value.min, value.max]);
  function edit(key: "min" | "max", amount: string) {
    const next = { ...draft, [key]: amount };
    setDraft(next);
    if (
      live &&
      [next.min, next.max].every((v) => v === "" || (/^\d+$/.test(v) && Number(v) <= 9999999999)) &&
      !(next.min && next.max && Number(next.max) < Number(next.min))
    )
      onChange(next);
  }
  function commit() {
    if (
      [draft.min, draft.max].some(
        (amount) => amount !== "" && (!/^\d+$/.test(amount) || Number(amount) > 9999999999),
      )
    ) {
      setError("금액은 0~9,999,999,999원 사이의 정수로 입력해 주세요.");
      return;
    }
    if (draft.min && draft.max && Number(draft.max) < Number(draft.min)) {
      setError("최대 금액은 최소 금액 이상이어야 합니다.");
      return;
    }
    setError("");
    if (draft.min !== value.min || draft.max !== value.max) onChange(draft);
  }
  return (
    <fieldset className="fee-range" disabled={disabled}>
      <legend>
        {label} <span className="small-muted">원</span>
      </legend>
      <div className="range-inputs">
        {(["min", "max"] as const).map((key, index) => (
          <label key={key}>
            <span className="sr-only">
              {label} {index ? "최대" : "최소"}
            </span>
            <input
              type="number"
              min="0"
              max="9999999999"
              step="1"
              inputMode="numeric"
              placeholder={index ? "최대 · 제한 없음" : "최소 · 0"}
              aria-invalid={!!error}
              aria-describedby={error ? id : undefined}
              value={draft[key]}
              onChange={(event) => edit(key, event.target.value)}
              onBlur={commit}
              onKeyDown={(event) => {
                if (event.key === "Enter") {
                  event.preventDefault();
                  commit();
                }
              }}
            />
          </label>
        ))}
      </div>
      {resetLabel ? (
        <button
          type="button"
          className="inline-action"
          disabled={disabled || (!draft.min && !draft.max)}
          onClick={() => {
            setDraft({ min: "", max: "" });
            setError("");
            onChange({ min: "", max: "" });
          }}
        >
          {resetLabel}
        </button>
      ) : null}
      {error ? (
        <p id={id} className="field-error" role="alert">
          {error}
        </p>
      ) : null}
    </fieldset>
  );
}
