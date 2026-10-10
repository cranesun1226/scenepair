"use client";

import { Modal } from "./ui";

export function EndingConfirmation({
  action,
  target,
  busy,
  error,
  onCancel,
  onConfirm,
  confirmDisabled,
  onRetry,
}: {
  action: string;
  target: string;
  busy: boolean;
  error?: string;
  onCancel: () => void;
  onConfirm: () => void;
  confirmDisabled?: boolean;
  onRetry?: () => void;
}) {
  return (
    <Modal title={`${action} 확인`} onClose={onCancel} busy={busy} dirty={false} standalone>
      <p>
        <strong>{target}</strong>
      </p>
      <p>
        {action} 후에는 이 대화에서 협의를 이어갈 수 없습니다. 대화와 협업 기록은 남습니다. 이
        작업은 되돌릴 수 없습니다.
      </p>
      {error ? (
        <p className="notice" role="alert">
          {error}
        </p>
      ) : null}
      <div className="form-actions">
        <button
          type="button"
          className="button quiet"
          autoFocus
          data-dialog-initial-focus
          disabled={busy}
          onClick={onCancel}
        >
          계속 협의
        </button>
        {onRetry ? (
          <button type="button" className="button quiet" disabled={busy} onClick={onRetry}>
            최신 상태 다시 확인
          </button>
        ) : null}
        <button
          type="button"
          className="button danger"
          disabled={busy || confirmDisabled}
          onClick={onConfirm}
        >
          {busy ? "처리 중…" : action}
        </button>
      </div>
    </Modal>
  );
}
