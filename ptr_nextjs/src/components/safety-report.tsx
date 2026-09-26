"use client";

import { useEffect, useState, type FormEvent } from "react";
import { matchingApi, type SafetyBlock } from "@/lib/matching-api";
import { REPORT_REASONS, validateReportInput } from "@/lib/safety";
import { EmptyState, SectionHeader, Select } from "./ui";
import { useUnsavedChanges } from "./use-unsaved-changes";

export function ReportButton({ offerId, inquiryId, side, csrf }: { offerId?: string; inquiryId?: string; side: "business" | "creator"; csrf: string }) {
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const [detail, setDetail] = useState("");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const prefix = side === "business" ? "business" : "matching";
  const protection = useUnsavedChanges(!!reason || !!detail, busy, undefined, () => { setReason(""); setDetail(""); });

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const invalid = validateReportInput({ reason, detail });
    if (invalid || busy) { setNotice(invalid); return; }
    setBusy(true); setNotice("");
    try {
      await matchingApi(`${prefix}/reports/`, csrf, { offer_id: offerId, inquiry_id: inquiryId, reason, detail: detail.trim() });
      setNotice("신고가 접수되었습니다. 검토 후 처리 결과는 별도로 안내하지 않습니다.");
      setReason(""); setDetail("");
    } catch (error) { setNotice((error as Error).message); }
    finally { setBusy(false); }
  }

  return <div className="report-wrap">
    <button type="button" className="button quiet" disabled={busy} aria-expanded={open} onClick={() => { protection.request(() => { setOpen(previous => !previous); setNotice(""); }); }}>신고</button>
    {protection.dialog}
    {open ? <form className="matching-form report-form" data-form-autosave onSubmit={submit}>
      <Select disabled={busy} id={`report-reason-${offerId || inquiryId}`} label="신고 사유" value={reason} onChange={setReason} options={REPORT_REASONS} />
      <label className="full-width">신고 내용 (선택)<textarea disabled={busy} maxLength={1000} rows={2} value={detail} onChange={event => setDetail(event.target.value)} placeholder="어떤 일이 있었는지 알려주세요" /></label>
      {notice ? <p role={notice.startsWith("신고가 접수") ? "status" : "alert"} className="small-muted">{notice}</p> : null}
      <div className="form-actions"><button className="button danger" type="submit" disabled={busy || !reason}>신고 접수</button></div>
    </form> : null}
  </div>;
}

export function BlockButton({ offerId, inquiryId, side, csrf }: { offerId?: string; inquiryId?: string; side: "business" | "creator"; csrf: string }) {
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const prefix = side === "business" ? "business" : "matching";
  useUnsavedChanges(false, busy);

  async function block() {
    setBusy(true); setNotice("");
    try {
      await matchingApi(`${prefix}/blocks/`, csrf, { offer_id: offerId, inquiry_id: inquiryId });
      setNotice("상대방을 차단했습니다. 설정에서 해제할 수 있습니다.");
      setConfirming(false);
    } catch (error) { setNotice((error as Error).message); }
    finally { setBusy(false); }
  }

  if (!confirming) return <div className="report-wrap"><button type="button" className="button quiet" disabled={busy} onClick={() => { setConfirming(true); setNotice(""); }}>차단</button>{notice ? <p role="status" className="small-muted">{notice}</p> : null}</div>;
  return <div className="report-wrap">
    <p className="small-muted">{side === "business" ? "상대 채널이 탐색에서 숨겨지고 새 제안·문의를 시작할 수 없습니다." : "상대 기업의 캠페인이 탐색에서 숨겨지고 새 지원·문의를 시작할 수 없습니다."} 차단할까요?</p>
    {notice ? <p role="alert" className="small-muted">{notice}</p> : null}
    <div className="form-actions"><button type="button" className="button danger" disabled={busy} onClick={() => void block()}>차단하기</button><button type="button" className="button quiet" disabled={busy} onClick={() => setConfirming(false)}>취소</button></div>
  </div>;
}

export function BlockList({ side, csrf }: { side: "business" | "creator"; csrf: string }) {
  const [blocks, setBlocks] = useState<SafetyBlock[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const prefix = side === "business" ? "business" : "matching";
  useUnsavedChanges(false, busy);

  async function reload() {
    const data = await matchingApi<{ blocks: SafetyBlock[] }>(`${prefix}/blocks/`);
    setBlocks(data.blocks); setLoaded(true);
  }

  useEffect(() => {
    void reload().catch(e => { setError((e as Error).message); setLoaded(true); });
  }, []);

  async function unblock(id: number) {
    setBusy(true); setError("");
    try { await matchingApi(`${prefix}/blocks/${id}/delete/`, csrf, {}); await reload(); }
    catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  return <section className="report-section settings"><SectionHeader title="차단 관리" description={side === "business" ? "차단한 채널과 새 협업을 시작할 수 없습니다. 기존 대화·거래 기록은 보관됩니다." : "차단한 기업과 새 협업을 시작할 수 없습니다. 기존 대화·거래 기록은 보관됩니다."} />
    {error ? <div role="alert" className="notice">{error}</div> : null}
    {!loaded ? <p className="small-muted" role="status">차단 목록을 불러오고 있습니다…</p> : error && !blocks.length ? <button className="button quiet" disabled={busy} onClick={() => { setError(""); void reload().catch(e => setError((e as Error).message)); }}>다시 불러오기</button> : blocks.length ? <div className="card-list">{blocks.map(block => <div className="document-row" key={block.id}><span>{block.display}</span><button className="button quiet" disabled={busy} onClick={() => void unblock(block.id)}>차단 해제</button></div>)}</div> : <EmptyState compact title="차단한 상대방이 없습니다" />}
  </section>;
}
