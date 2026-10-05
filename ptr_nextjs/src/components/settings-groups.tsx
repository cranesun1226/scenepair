"use client";

import { useState } from "react";
import { ConfirmDialog, LegalNotice, SectionHeader } from "./ui";
import { LegalAccount } from "./legal-account";
import { guardNavigation } from "./use-unsaved-changes";

export function SettingsGroups({
  side,
  csrf,
  contact,
  userName,
  busy,
  onToggleEmail,
  onLogout,
  onWithdraw,
}: {
  side: "business" | "creator";
  csrf: string;
  contact: { email: string; email_verified: boolean; email_enabled: boolean };
  userName: string;
  busy: boolean;
  onToggleEmail: (enabled: boolean) => void;
  onLogout: () => void;
  onWithdraw: () => void;
}) {
  const [leaving, setLeaving] = useState(false);
  const creator = side === "creator";
  return (
    <div className="settings-groups">
      <SectionHeader title="설정" />
      <section className="settings-group">
        <h3>계정</h3>
        <div>
          <strong>{userName}</strong>
          <p className="small-muted">
            {creator ? "카카오 계정" : "이메일 계정"}으로 로그인 중입니다.
          </p>
        </div>
      </section>
      <section className="settings-group">
        <h3>알림</h3>
        <div>
          {contact.email_verified && contact.email ? (
            <div className="switch-field">
              <button
                type="button"
                role="switch"
                aria-checked={contact.email_enabled}
                aria-label="이메일 알림"
                disabled={busy}
                className={contact.email_enabled ? "switch active" : "switch"}
                onClick={() => onToggleEmail(!contact.email_enabled)}
              >
                <span className="switch-knob" aria-hidden="true" />
              </button>
              <span className="switch-text">
                진행 안내를 {creator ? "카카오 계정 이메일로도 받기" : "이메일로도 받기"}
                <small>{contact.email}</small>
                <small role="status">
                  {busy
                    ? "변경 처리 중…"
                    : contact.email_enabled
                      ? "이메일 알림 켜짐"
                      : "이메일 알림 꺼짐"}
                </small>
              </span>
            </div>
          ) : (
            <p className="small-muted">
              {creator ? "카카오 계정에 확인된 이메일이 없어" : "확인된 이메일이 없어"} 이메일
              알림을 사용할 수 없습니다. 진행 안내는 채팅에서 확인할 수 있습니다.
            </p>
          )}
        </div>
      </section>
      <LegalAccount csrf={csrf} onChanged={() => window.location.reload()} />
      <section className="settings-group">
        <h3>계정 관리</h3>
        <div>
          <div className="form-actions">
            <button
              className="button quiet"
              disabled={busy}
              onClick={() => guardNavigation(onLogout)}
            >
              로그아웃
            </button>
            <button className="button danger" disabled={busy} onClick={() => setLeaving(true)}>
              회원 탈퇴
            </button>
          </div>
          <ConfirmDialog
            open={leaving}
            danger
            busy={busy}
            title="탈퇴할까요?"
            description="탈퇴는 즉시 확정됩니다. 연락처·알림·연결 정보는 바로 삭제되고, 법정 거래 증빙은 5년, 불만·분쟁 기록은 3년간 별도로 보관합니다. 일반 대화에는 거래 증빙의 보존기간을 일괄 적용하지 않습니다. 진행 중인 협업은 정산을 마친 뒤 탈퇴할 수 있습니다."
            confirmLabel="탈퇴하기"
            onCancel={() => setLeaving(false)}
            onConfirm={() => {
              setLeaving(false);
              onWithdraw();
            }}
          />
          <LegalNotice />
        </div>
      </section>
    </div>
  );
}
