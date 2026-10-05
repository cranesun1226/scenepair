"use client";

import { useState, type FormEvent } from "react";
import { matchingApi } from "@/lib/matching-api";
import { REPORT_REASONS, validateReportInput } from "@/lib/safety";
import { Select } from "./ui";
import { useUnsavedChanges } from "./use-unsaved-changes";

export function ReportButton({
  offerId,
  inquiryId,
  side,
  csrf,
}: {
  offerId?: string;
  inquiryId?: string;
  side: "business" | "creator";
  csrf: string;
}) {
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const [detail, setDetail] = useState("");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const prefix = side === "business" ? "business" : "matching";
  const protection = useUnsavedChanges(!!reason || !!detail, busy, undefined, () => {
    setReason("");
    setDetail("");
  });

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const invalid = validateReportInput({ reason, detail });
    if (invalid || busy) {
      setNotice(invalid);
      return;
    }
    setBusy(true);
    setNotice("");
    try {
      await matchingApi(`${prefix}/reports/`, csrf, {
        offer_id: offerId,
        inquiry_id: inquiryId,
        reason,
        detail: detail.trim(),
      });
      setNotice("신고가 접수되었습니다. 검토 후 처리 결과는 별도로 안내하지 않습니다.");
      setReason("");
      setDetail("");
    } catch (error) {
      setNotice((error as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="report-wrap">
      <button
        type="button"
        className="button quiet"
        disabled={busy}
        aria-expanded={open}
        onClick={() => {
          protection.request(() => {
            setOpen((previous) => !previous);
            setNotice("");
          });
        }}
      >
        신고
      </button>
      {protection.dialog}
      {open ? (
        <form className="matching-form report-form" data-form-autosave onSubmit={submit}>
          <Select
            disabled={busy}
            id={`report-reason-${offerId || inquiryId}`}
            label="신고 사유"
            value={reason}
            onChange={setReason}
            options={REPORT_REASONS}
          />
          <label className="full-width">
            신고 내용 (선택)
            <textarea
              disabled={busy}
              maxLength={1000}
              rows={2}
              value={detail}
              onChange={(event) => setDetail(event.target.value)}
              placeholder="어떤 일이 있었는지 알려주세요"
            />
          </label>
          {notice ? (
            <p role={notice.startsWith("신고가 접수") ? "status" : "alert"} className="small-muted">
              {notice}
            </p>
          ) : null}
          <div className="form-actions">
            <button className="button danger" type="submit" disabled={busy || !reason}>
              신고 접수
            </button>
          </div>
        </form>
      ) : null}
    </div>
  );
}
