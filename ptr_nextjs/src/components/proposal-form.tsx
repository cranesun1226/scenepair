"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { ApiError } from "@/lib/creator-api";
import { matchingApi, type Collaboration, type CreatorChannel, type ContactThread, type Offer } from "@/lib/matching-api";
import { PPL_TYPES } from "@/lib/matching-options";
import { SHARED_DATA_OPTIONS, validateApplicationInput, validateProposalInput } from "@/lib/safety";
import { afterFormSaved, useFormProtection } from "./use-unsaved-changes";
import { ExactFeeInput } from "./fee-exact";
import { FeeRangePicker, type FeeRange } from "./fee-range";
import { Chips, Select } from "./ui";

type Props = { side: "business" | "creator"; csrf: string; channelId: string; advertiserId?: string; inquiryId?: string; initialType?: string | null; onChanged: () => Promise<void>; onOpenThread: (id: string) => void };
export function ProposalForm({ side, csrf, channelId, advertiserId, inquiryId, initialType, onChanged, onOpenThread }: Props) {
  const [prices, setPrices] = useState<Record<string, number> | null>(null);
  const [ppl, setPpl] = useState(initialType || "");
  const [fee, setFee] = useState("");
  const [range, setRange] = useState<FeeRange>({ min: "", max: "" });
  const [idea, setIdea] = useState("");
  const [schedule, setSchedule] = useState("");
  const [shared, setShared] = useState<string[]>([]);
  const [consent, setConsent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  const [pending, setPending] = useState<Record<string, unknown> | null>(null);
  const attempt = useRef(crypto.randomUUID());
  const protection = useFormProtection(`${side}:${channelId}:${advertiserId || inquiryId || ""}`, busy);
  useEffect(() => {
    const controller = new AbortController();
    setPrices(null);
    const fetchPrices = side === "creator"
      ? matchingApi<{ profile: Collaboration }>(`matching/channels/${channelId}/profile/`, undefined, undefined, controller.signal).then(r => r.profile.prices)
      : matchingApi<{ creator: CreatorChannel }>(`business/creators/${channelId}/`, undefined, undefined, controller.signal).then(r => Object.fromEntries(r.creator.prices.map(p => [p.ppl_type, p.price])));
    void fetchPrices.then(values => {
      if (controller.signal.aborted) return;
      setPrices(values);
      const code = initialType && values[initialType] ? initialType : Object.keys(values)[0] || "";
      setPpl(code); setFee(values[code] ? String(values[code]) : "");
      setRange({ min: values[code] ? String(values[code]) : "", max: values[code] ? String(values[code]) : "" });
    }).catch(e => { if (!controller.signal.aborted) setError(e.message); });
    return () => controller.abort();
  }, [side, channelId, initialType, retry]);
  function choose(code: string) { setPpl(code); setFee(String(prices?.[code] || "")); }
  async function submit(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    let payload = pending;
    if (!payload) {
      const invalid = side === "creator" ? validateApplicationInput({ fee: Number(fee), pplType: ppl, idea, schedule, sharedFields: shared }) : validateProposalInput({ feeMin: range.min === "" ? NaN : Number(range.min), feeMax: range.max === "" ? null : Number(range.max), note: idea });
      if (invalid || !ppl || !prices?.[ppl] || side === "creator" && !consent) { setError(invalid || "유형과 기업 전달 동의를 확인해 주세요."); return; }
      payload = side === "creator" ? { channel_id: channelId, ppl_type: ppl, creator_fee: Number(fee), idea: idea.trim(), available_schedule: schedule.trim(), shared_fields: shared, delivery_consent: true, client_key: attempt.current } : { channel_id: channelId, ppl_type: ppl, proposed_fee_min: Number(range.min), proposed_fee_max: range.max === "" ? null : Number(range.max), business_note: idea.trim(), client_key: attempt.current };
      setPending(payload);
    }
    setBusy(true); setError("");
    try {
      const path = inquiryId ? `${side === "business" ? "business" : "matching"}/inquiries/${inquiryId}/convert/` : side === "creator" ? `matching/advertisers/${advertiserId}/pitch/` : "business/offers/propose/";
      const result = await matchingApi<{ offer?: Offer; thread?: ContactThread }>(path, csrf, payload);
      await onChanged().catch(() => {});
      const thread = result.thread || { kind: "offer", id: result.offer!.id };
      afterFormSaved(() => onOpenThread(`${thread.kind}:${thread.id}`));
    } catch (e) {
      setError((e as Error).message);
      if (e instanceof ApiError && !["INTERNAL_ERROR", "NETWORK_ERROR"].includes(e.code)) setPending(null);
    } finally { setBusy(false); }
  }
  return <div ref={protection.root}>
    {protection.dialog}
    <form className="matching-form ph-no-capture" onSubmit={submit}>
      {error ? <p className="notice" role="alert">{error}{!prices ? <button className="inline-action" type="button" onClick={() => { setError(""); setRetry(v => v + 1); }}>다시 불러오기</button> : null}</p> : null}
      <fieldset disabled={busy || !!pending || !prices} className="form-section">
        <Select id={`proposal-type-${channelId}`} label="PPL 유형" value={ppl} onChange={choose} options={PPL_TYPES.filter(type => prices?.[type.value])} />
        {side === "creator" ? <ExactFeeInput label="희망 보수" value={fee} onChange={setFee} /> : <FeeRangePicker label="제안 보수" value={range} onChange={setRange} />}
        <label>{side === "creator" ? "콘텐츠 아이디어" : "제안 메시지"}<textarea aria-label={side === "creator" ? "콘텐츠 아이디어" : "제안 메시지"} required maxLength={5000} value={idea} onChange={e => setIdea(e.target.value)} /></label>
        {side === "creator" ? <><label>가능 일정<input required maxLength={300} value={schedule} onChange={e => setSchedule(e.target.value)} /></label><Chips label="기업 확인 후 공유할 분석 자료" options={SHARED_DATA_OPTIONS} values={shared} onChange={setShared} /><label className="consent"><input className="check" type="checkbox" required checked={consent} onChange={e => setConsent(e.target.checked)} /><span>제안 내용과 공개 채널 정보를 이 기업에 전달하는 데 동의합니다.</span></label></> : null}
      </fieldset>
      {pending && !busy ? <p className="small-muted">전송 결과를 확인하지 못했습니다. 같은 제안으로 다시 확인합니다.</p> : null}
      <button className="button primary" type="submit" disabled={busy || !prices}>{busy ? "접수 중…" : pending ? "전송 결과 다시 확인" : side === "creator" ? "역제안 보내기" : "제안 보내기"}</button>
    </form>
  </div>;
}
