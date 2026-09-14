"use client";

import { useId, useRef, useState } from "react";
import { DisclosureActions } from "@/components/disclosure-actions";
import { mutateSeed, type SeedPreparation } from "@/lib/seed";

type Action = "archive" | "trash" | "restore";
const labels: Record<Action, string> = { archive: "보관", trash: "휴지통으로 이동", restore: "복원" };
const descriptions: Record<Action, string> = {
  archive: "진행 중인 AI 제작·검토와 최종 승인을 해제하고 보관합니다. 제품 정보와 완성 소재는 유지되며 자동 삭제되지 않아요. 다시 작업할 때 소재를 확인하고 승인해주세요.",
  trash: "휴지통으로 이동하고 AI 제작·검토와 최종 승인을 해제합니다. 30일 안에 복원할 수 있으며, 이후 광고 입력과 소재는 영구 삭제됩니다. 참가·결제 기록은 유지돼요.",
  restore: "내 광고로 돌아갑니다. 중단된 AI 제작·검토와 승인은 자동으로 재개되지 않아요. 현재 정보를 확인한 뒤 이어서 작업해주세요.",
};

export function SeedLifecycleActions({ id, version, name, status, actions, disabled, onUpdated }: {
  id: string; version: number; name: string; status: string; actions: string[]; disabled?: boolean;
  onUpdated: (preparation: SeedPreparation, notice: string) => void | Promise<void>;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const trigger = useRef<HTMLButtonElement | null>(null);
  const headingId = useId();
  const [pending, setPending] = useState<Action>("archive");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const label = (action: Action) => action === "restore" && status === "archived" ? "다시 작업하기" : labels[action];

  async function submit() {
    if (busy) return;
    setBusy(true); setError("");
    try {
      const result = await mutateSeed(id, pending, version, { confirm: true });
      dialog.current?.close();
      await onUpdated(result.preparation, pending === "archive" ? "광고를 보관했어요. 보관함에서 다시 작업할 수 있어요." : pending === "trash" ? "휴지통으로 이동했어요. 30일 안에 복원할 수 있어요." : "광고를 복원했어요. 내용을 확인한 뒤 이어서 작업해주세요.");
    } catch (caught) { setError(caught instanceof Error ? caught.message : "처리하지 못했어요. 다시 시도해주세요."); }
    finally { setBusy(false); }
  }

  if (!actions.some(action => ["archive", "restore", "trash"].includes(action))) return null;

  return <div className="seed-lifecycle-actions">
    <DisclosureActions label="광고 관리">{(["archive", "restore", "trash"] as Action[]).filter(action => actions.includes(action)).map(action => <button key={action} className={`button small secondary ${action === "trash" ? "seed-danger" : ""}`} disabled={disabled || busy} type="button" onClick={event => {
      trigger.current = event.currentTarget; setPending(action); setError(""); dialog.current?.showModal();
    }}>{label(action)}</button>)}</DisclosureActions>
    <dialog ref={dialog} className="seed-approval-dialog seed-lifecycle-dialog" aria-labelledby={headingId} onCancel={event => { if (busy) event.preventDefault(); }} onClose={() => { const menu = trigger.current?.closest("details"); if (menu) { menu.open = false; menu.querySelector("summary")?.focus(); } else trigger.current?.focus(); }}>
      <h2 id={headingId}>{name || "이 광고"} · {label(pending)}</h2>
      <p>{descriptions[pending]}</p>
      {error && <p role="alert" className="seed-form-error">{error}</p>}
      <div className="seed-inline-actions"><button type="button" className="button secondary" disabled={busy} onClick={() => dialog.current?.close()}>닫기</button><button type="button" className={pending === "trash" ? "danger-button solid" : "button"} disabled={busy} onClick={() => void submit()}>{busy ? "처리 중…" : label(pending)}</button></div>
    </dialog>
  </div>;
}
