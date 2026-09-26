"use client";

import { useEffect, useState, type FormEvent } from "react";
import { matchingApi, type SafetyBlock } from "@/lib/matching-api";
import { REPORT_REASONS, validateReportInput } from "@/lib/safety";
import { EmptyState, SectionHeader, Select } from "./ui";

export function ReportButton({ offerId, inquiryId, side, csrf }: { offerId?: string; inquiryId?: string; side: "business" | "creator"; csrf: string }) {
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const [detail, setDetail] = useState("");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const prefix = side === "business" ? "business" : "matching";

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
    <button type="button" className="button quiet" aria-expanded={open} onClick={() => { setOpen(previous => !previous); setNotice(""); }}>신고</button>
    {open ? <form className="matching-form report-form" onSubmit={submit}>
      <Select id={`report-reason-${offerId || inquiryId}`} label="신고 사유" value={reason} onChange={setReason} options={REPORT_REASONS} />
      <label className="full-width">신고 내용 (선택)<textarea maxLength={1000} rows={2} value={detail} onChange={event => setDetail(event.target.value)} placeholder="어떤 일이 있었는지 알려주세요" /></label>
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
    <p className="small-muted">상대방의 캠페인이 목록에 보이지 않고 서로 새로 지원할 수 없습니다. 차단할까요?</p>
    {notice ? <p role="alert" className="small-muted">{notice}</p> : null}
    <div className="form-actions"><button type="button" className="button danger" disabled={busy} onClick={() => void block()}>차단하기</button><button type="button" className="button quiet" disabled={busy} onClick={() => setConfirming(false)}>취소</button></div>
  </div>;
}

export function BlockList({ side, csrf }: { side: "business" | "creator"; csrf: string }) {
  const [blocks, setBlocks] = useState<SafetyBlock[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const prefix = side === "business" ? "business" : "matching";

  async function reload() {
    const data = await matchingApi<{ blocks: SafetyBlock[] }>(`${prefix}/blocks/`);
    setBlocks(data.blocks);
  }

  useEffect(() => {
    void reload().catch(e => setError((e as Error).message));
  }, []);

  async function unblock(id: number) {
    setBusy(true); setError("");
    try { await matchingApi(`${prefix}/blocks/${id}/delete/`, csrf, {}); await reload(); }
    catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  return <section className="report-section settings"><SectionHeader title="차단" description="차단하면 상대방의 캠페인이 목록에 보이지 않고 서로 새로 지원할 수 없습니다. 이미 오간 지원·대화 기록은 보관됩니다." />
    {error ? <div role="alert" className="notice">{error}</div> : null}
    {blocks.length ? <div className="card-list">{blocks.map(block => <div className="document-row" key={block.id}><span>{block.display}</span><button className="button quiet" disabled={busy} onClick={() => void unblock(block.id)}>차단 해제</button></div>)}</div> : <EmptyState title="차단한 상대방이 없습니다" description="차단한 상대방이 이곳에 표시됩니다." />}
  </section>;
}
