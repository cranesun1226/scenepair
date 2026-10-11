"use client";

import { useEffect, useId, useImperativeHandle, useRef, useState, type Ref } from "react";
import { validateFeeRange } from "@/lib/safety";

export type FeeRange = { min: string; max: string };
export type FeeRangeActions = { validate: () => FeeRange | null };
type RangeError = { key: keyof FeeRange; message: string };

export function FeeRangePicker({
  label,
  value,
  onChange,
  disabled,
  resetLabel,
  live = false,
  required = false,
  actionRef,
}: {
  label: string;
  value: FeeRange;
  onChange: (range: FeeRange) => void;
  disabled?: boolean;
  resetLabel?: string;
  live?: boolean;
  required?: boolean;
  actionRef?: Ref<FeeRangeActions>;
}) {
  const [draft, setDraft] = useState(value);
  const [error, setError] = useState<RangeError | null>(null);
  const inputs = useRef<Partial<Record<keyof FeeRange, HTMLInputElement>>>({});
  const id = useId();
  useEffect(() => {
    setDraft(value);
    setError(null);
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
  function rangeError(): RangeError | null {
    for (const key of ["min", "max"] as const) {
      const amount = draft[key];
      if (amount !== "" && (!/^\d+$/.test(amount) || Number(amount) > 9999999999))
        return { key, message: "금액은 0~9,999,999,999원 사이의 정수로 입력해 주세요." };
    }
    if (draft.min && draft.max && Number(draft.max) < Number(draft.min)) {
      return { key: "max", message: "최대 금액은 최소 금액 이상이어야 합니다." };
    }
    const requiredError = required
      ? validateFeeRange(
          draft.min === "" ? NaN : Number(draft.min),
          draft.max === "" ? null : Number(draft.max),
          label,
        )
      : "";
    return requiredError ? { key: "min", message: requiredError } : null;
  }
  function validate(focus = false) {
    const nextError = rangeError();
    setError(nextError);
    if (nextError) {
      if (focus) inputs.current[nextError.key]?.focus();
      return null;
    }
    return { ...draft };
  }
  function commit() {
    const next = validate();
    if (next && (next.min !== value.min || next.max !== value.max)) onChange(next);
  }
  // 필터는 유효한 값만 적용하되, 제출 폼은 화면에 입력된 최신 값 자체를 검증한다.
  useImperativeHandle(actionRef, () => ({ validate: () => validate(true) }));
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
              ref={(node) => {
                if (node) inputs.current[key] = node;
                else delete inputs.current[key];
              }}
              type="number"
              min="0"
              max="9999999999"
              step="1"
              inputMode="numeric"
              required={required && key === "min"}
              placeholder={index ? "최대 · 제한 없음" : "최소 · 0"}
              aria-invalid={error?.key === key}
              aria-describedby={
                error ? (error.key === key ? id : undefined) : required ? id : undefined
              }
              value={draft[key]}
              onChange={(event) => edit(key, event.target.value)}
              onBlur={commit}
              onInvalid={(event) => {
                setError(rangeError() || { key, message: event.currentTarget.validationMessage });
              }}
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
            setError(null);
            onChange({ min: "", max: "" });
          }}
        >
          {resetLabel}
        </button>
      ) : null}
      {error || required ? (
        <p
          id={id}
          className={`${error ? "field-error" : "small-muted"}${required ? " fee-range-feedback" : ""}`}
          role={error ? "alert" : undefined}
        >
          {error?.message || "최소 금액은 필수이며, 최대 금액은 비워둘 수 있습니다."}
        </p>
      ) : null}
    </fieldset>
  );
}
