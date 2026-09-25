"use client";

import { PPL_TYPES, feeWonLabel } from "@/lib/matching-options";

export function ExactFeeInput({ id, label, value, onChange, disabled, hint }: { id?: string; label: string; value: string; onChange: (value: string) => void; disabled?: boolean; hint?: string }) {
  const preview = feeWonLabel(value === "" ? null : Number(value));
  const note = preview ? `확정가 ${preview}` : hint;
  const noteId = id && note ? `${id}-note` : undefined;
  return <label className="exact-fee">{label}
    <input id={id} type="number" min="1" step="1" inputMode="numeric" placeholder="확정가 (원)" aria-label={label} aria-describedby={noteId} disabled={disabled} value={value} onChange={e => onChange(e.target.value)} />
    {note ? <small id={noteId}>{note}</small> : null}
  </label>;
}

export function PplPriceRows({ value, onChange, disabled }: { value: Record<string, string>; onChange: (value: Record<string, string>) => void; disabled?: boolean }) {
  function toggle(code: string, enabled: boolean) {
    if (enabled) onChange({ ...value, [code]: value[code] || "" });
    else {
      const next = { ...value };
      delete next[code];
      onChange(next);
    }
  }
  function row(type: typeof PPL_TYPES[number]) {
    const enabled = type.value in value;
    return <div className="ppl-price-row" key={type.value}>
      <label className="consent"><input type="checkbox" className="check" checked={enabled} disabled={disabled} onChange={e => toggle(type.value, e.target.checked)} /><span>{type.label}</span></label>
      <p className="ppl-type-description">{type.description}</p>
      {enabled ? <ExactFeeInput label={`${type.label} 확정가`} value={value[type.value]} disabled={disabled} onChange={amount => onChange({ ...value, [type.value]: amount })} /> : null}
    </div>;
  }
  return <fieldset className="ppl-price-rows">
    <legend>유형별 확정가</legend>
    <p className="ppl-guidance">제공하는 유형을 1개 이상 선택해 주세요.</p>
    {PPL_TYPES.map(row)}
  </fieldset>;
}
