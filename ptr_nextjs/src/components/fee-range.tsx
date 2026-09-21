"use client";

import { useState } from "react";
import { FEE_BOUNDARIES, feeRangeLabel } from "@/lib/matching-options";
import { Chips } from "./ui";

export type FeeRange = { min: string; max: string };

function derivePicks(range: FeeRange): string[] {
  const picks: string[] = [];
  if (range.min !== "" && FEE_BOUNDARIES.some(item => item.value === range.min)) picks.push(range.min);
  if (range.max === "") {
    if (range.min !== "") picks.push("inf");
  } else if (FEE_BOUNDARIES.some(item => item.value === range.max)) {
    picks.push(range.max);
  }
  return picks;
}

function emitPicks(picks: string[]): FeeRange | null {
  if (picks.length !== 2) return null;
  const numbers = picks.map(item => item === "inf" ? null : Number(item));
  if (numbers.includes(null)) {
    const other = numbers.find(item => item !== null) as number;
    return { min: String(other), max: "" };
  }
  const [a, b] = (numbers as number[]).sort((x, y) => x - y);
  return { min: String(a), max: String(b) };
}

export function FeeRangePicker({ label, value, onChange, disabled, resetLabel }: { label: string; value: FeeRange; onChange: (range: FeeRange) => void; disabled?: boolean; resetLabel?: string }) {
  const [manual, setManual] = useState(false);
  const [picks, setPicks] = useState<string[] | null>(null);
  const current = picks ?? derivePicks(value);
  const summary = feeRangeLabel(value.min === "" ? null : Number(value.min), value.max === "" ? null : Number(value.max));

  function toggle(next: string[]) {
    if (next.length > 2) return;
    if (next.length < 2) {
      setPicks(next);
      return;
    }
    const emitted = emitPicks(next);
    if (emitted) onChange(emitted);
    setPicks(null);
  }

  return <div className="chip-field">
    <Chips label={label} options={FEE_BOUNDARIES} values={current} onChange={toggle} disabled={disabled} />
    <p className="small-muted">경계 숫자 2개를 고르면 최소·최대로 들어갑니다.{summary ? <span role="status"> 현재: {summary}</span> : ""}{resetLabel ? <> <button type="button" className="inline-action" disabled={disabled || (!current.length && value.min === "" && value.max === "")} onClick={() => { setPicks(null); onChange({ min: "", max: "" }); }}>{resetLabel}</button></> : null}</p>
    <label className="consent"><input type="checkbox" className="check" checked={manual} disabled={disabled} onChange={e => setManual(e.target.checked)} /><span>직접 입력</span></label>
    {manual ? <div className="range-inputs">
      <input type="number" min="0" inputMode="numeric" placeholder="최소 (원)" aria-label={`${label} 최소`} disabled={disabled} value={value.min} onChange={e => { setPicks(null); onChange({ ...value, min: e.target.value }); }} />
      <span className="range-sep">~</span>
      <input type="number" min="0" inputMode="numeric" placeholder="최대 (원, 비우면 상한 없음)" aria-label={`${label} 최대`} disabled={disabled} value={value.max} onChange={e => { setPicks(null); onChange({ ...value, max: e.target.value }); }} />
    </div> : null}
  </div>;
}
