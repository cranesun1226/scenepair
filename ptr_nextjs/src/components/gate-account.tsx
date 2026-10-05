"use client";

import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { matchingApi } from "@/lib/matching-api";
import { isKeyboardActivation } from "@/lib/focus-origin";
import { AnchoredPopover } from "./anchored-popover";
import { DisclosureCaret, ConfirmDialog } from "./ui";

/** 인증 퍼널 하단의 최소 계정 탈출구. 양 역할 게이트가 공유한다. */
export function GateAccountActions({
  csrf,
  busy,
  onLogout,
}: {
  csrf: string;
  busy: boolean;
  onLogout: () => void;
}) {
  const [interactive, setInteractive] = useState(false);
  useEffect(() => {
    setInteractive(true);
  }, []);
  const [leaving, setLeaving] = useState(false);
  const [withdrawing, setWithdrawing] = useState(false);
  const [error, setError] = useState("");
  const [open, setOpen] = useState(false);
  const anchor = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const item = useRef<HTMLButtonElement>(null);
  const viaKeyboard = useRef(false);
  const id = useId();

  useLayoutEffect(() => {
    if (open && viaKeyboard.current) item.current?.focus({ preventScroll: true });
  }, [open]);
  useEffect(() => {
    if (!leaving) return;
    // 확인창이 제거된 다음 프레임에 복원한다. Safari는 제거된 메뉴 항목으로
    // dialog의 기본 포커스 복원을 시도하면 body에 포커스를 남길 수 있다.
    return () => {
      requestAnimationFrame(() => trigger.current?.focus({ preventScroll: true }));
    };
  }, [leaving]);

  async function withdraw() {
    setWithdrawing(true);
    setError("");
    try {
      await matchingApi("account/withdraw/", csrf, { confirm: true });
      window.location.assign("/");
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setWithdrawing(false);
    }
  }

  return (
    <div className="gate-account">
      {error ? (
        <div role="alert" className="notice">
          {error}
        </div>
      ) : null}
      <div className="enrollment-secondary">
        <button
          type="button"
          className="enrollment-link"
          disabled={busy || !interactive}
          onClick={onLogout}
        >
          로그아웃
        </button>
        <div
          ref={anchor}
          className="gate-account-control"
          onKeyDown={(event) => {
            if (["ArrowDown", "ArrowUp", "Home", "End"].includes(event.key)) {
              event.preventDefault();
              viaKeyboard.current = true;
              if (open) item.current?.focus({ preventScroll: true });
              else setOpen(true);
            }
            if (event.key === "Tab" && open) {
              setOpen(false);
              trigger.current?.focus({ preventScroll: true });
            }
          }}
        >
          <button
            ref={trigger}
            id={id}
            type="button"
            className="gate-account-trigger"
            disabled={busy || withdrawing || !interactive}
            aria-haspopup="menu"
            aria-expanded={open}
            aria-controls={open ? `${id}-menu` : undefined}
            onClick={(event) => {
              viaKeyboard.current = isKeyboardActivation(event.detail);
              setOpen((previous) => !previous);
            }}
          >
            <span className="disclosure-label">계정 관리</span>
            <DisclosureCaret />
          </button>
          {open ? (
            <AnchoredPopover
              anchor={anchor}
              width={160}
              role="menu"
              id={`${id}-menu`}
              labelledBy={id}
              className="gate-account-menu"
              onDismiss={() => setOpen(false)}
            >
              <button
                ref={item}
                type="button"
                role="menuitem"
                disabled={busy || withdrawing}
                onClick={() => {
                  trigger.current?.focus({ preventScroll: true });
                  setOpen(false);
                  setLeaving(true);
                }}
              >
                탈퇴하기
              </button>
            </AnchoredPopover>
          ) : null}
        </div>
      </div>
      <ConfirmDialog
        open={leaving}
        danger
        busy={withdrawing}
        title="탈퇴할까요?"
        description="탈퇴는 즉시 확정됩니다. 연락처·알림·연결 정보는 바로 삭제되고, 제안·거래 기록은 5년간 보관됩니다."
        confirmLabel="탈퇴하기"
        onCancel={() => setLeaving(false)}
        onConfirm={() => {
          setLeaving(false);
          void withdraw();
        }}
      />
    </div>
  );
}
