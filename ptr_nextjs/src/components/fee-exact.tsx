"use client";

import { useRef, useState } from "react";
import { Placeholder } from "./loading-state";
import { PPL_TYPES, feeWonLabel } from "@/lib/matching-options";

export function ExactFeeInput({
  id,
  label,
  value,
  onChange,
  disabled,
  hint,
}: {
  id?: string;
  label: string;
  value: string;
  onChange: (value: string) => void;
  disabled?: boolean;
  hint?: string;
}) {
  const preview = feeWonLabel(value === "" ? null : Number(value));
  const note = preview ? `확정가 ${preview}` : hint;
  const noteId = id && note ? `${id}-note` : undefined;
  return (
    <label className="exact-fee">
      {label}
      <input
        id={id}
        type="number"
        min="1"
        step="1"
        inputMode="numeric"
        placeholder="확정가 (원)"
        aria-label={label}
        aria-describedby={noteId}
        disabled={disabled}
        value={value}
        onChange={(e) => onChange(e.target.value)}
      />
      {note ? <small id={noteId}>{note}</small> : null}
    </label>
  );
}

const shortDescriptions: Record<string, string> = {
  BRANDED: "브랜드 중심 영상",
  PLANNED: "영상 속 기획 광고 구간",
  SIMPLE: "짧은 제품 노출·언급",
  SHORTS: "쇼츠 한 편",
};

function PplMoneyInput({
  label,
  raw,
  disabled,
  autoFocus,
  onChange,
}: {
  label: string;
  raw: string;
  disabled?: boolean;
  autoFocus?: boolean;
  onChange: (value: string) => void;
}) {
  const input = useRef<HTMLInputElement>(null);
  const formatted = raw.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  return (
    <label className="ppl-price-input">
      <span className="sr-only">{label} 확정가</span>
      <span className="money-input">
        <input
          ref={input}
          type="text"
          inputMode="numeric"
          autoComplete="off"
          // 형식을 막 켰을 때만 금액 칸으로 이어서 입력하게 한다.
          autoFocus={autoFocus}
          placeholder="금액 입력"
          disabled={disabled}
          value={formatted}
          onChange={(event) => {
            const nextRaw = event.currentTarget.value.replace(/\D/g, "");
            const digitsBeforeCaret = event.currentTarget.value
              .slice(0, event.currentTarget.selectionStart ?? 0)
              .replace(/\D/g, "").length;
            onChange(nextRaw);
            window.requestAnimationFrame(() => {
              const field = input.current;
              if (!field || document.activeElement !== field) return;
              let position = 0;
              let digits = 0;
              while (position < field.value.length && digits < digitsBeforeCaret) {
                if (/\d/.test(field.value[position])) digits++;
                position++;
              }
              field.setSelectionRange(position, position);
            });
          }}
        />
        <span aria-hidden="true">원</span>
      </span>
    </label>
  );
}

export function PplPriceRows({
  value,
  onChange,
  disabled,
  variant,
  reservePriceSpace = false,
  loading = false,
}: {
  value: Record<string, string>;
  onChange: (value: Record<string, string>) => void;
  disabled?: boolean;
  variant?: "cards";
  reservePriceSpace?: boolean;
  loading?: boolean;
}) {
  const [focusCode, setFocusCode] = useState("");
  function toggle(code: string, enabled: boolean) {
    setFocusCode(enabled ? code : "");
    if (enabled) onChange({ ...value, [code]: value[code] || "" });
    else {
      const next = { ...value };
      delete next[code];
      onChange(next);
    }
  }
  function row(type: (typeof PPL_TYPES)[number]) {
    const enabled = !loading && type.value in value;
    return (
      <div className="ppl-price-row" key={type.value} data-enabled={enabled || undefined}>
        <div className="ppl-price-info">
          <label className="consent">
            <input
              type="checkbox"
              className="check"
              checked={enabled}
              disabled={disabled}
              onChange={(e) => toggle(type.value, e.target.checked)}
            />
            <span>{type.label}</span>
          </label>
          <p className="ppl-type-description">{shortDescriptions[type.value]}</p>
        </div>
        {loading ? (
          <span className="ppl-price-input">
            <span className="money-input">
              <Placeholder />
              <span className="money-input-unit">원</span>
            </span>
          </span>
        ) : enabled || reservePriceSpace ? (
          <PplMoneyInput
            label={type.label}
            raw={value[type.value] || ""}
            disabled={disabled || !enabled}
            autoFocus={focusCode === type.value}
            onChange={(amount) => onChange({ ...value, [type.value]: amount })}
          />
        ) : null}
      </div>
    );
  }
  return (
    <fieldset className={`ppl-price-rows${variant ? ` ppl-price-rows--${variant}` : ""}`}>
      <legend className="sr-only">유형별 확정가</legend>
      <div className="ppl-price-grid">{PPL_TYPES.map(row)}</div>
    </fieldset>
  );
}
