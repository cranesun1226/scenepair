"use client";
import Link from "next/link";
import { useId, useState, type FormEvent } from "react";
import { SectionHeader } from "@/components/ui";
import {
  AccountActions,
  EmailNotifications,
  type AccountSettingsProps,
} from "@/components/account-controls";
import { matchingApi } from "@/lib/matching-api";
export function AdvertiserSettings(props: AccountSettingsProps) {
  const [current, setCurrent] = useState("");
  const [password, setPassword] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const [showCurrent, setShowCurrent] = useState(false);
  const [showPassword, setShowPassword] = useState(false);
  const passwordId = useId();
  async function changePassword(event: FormEvent) {
    event.preventDefault();
    if (saving || props.busy) return;
    setSaving(true);
    setError("");
    setSuccess("");
    try {
      await matchingApi("business/auth/password-change/", props.csrf, {
        current_password: current,
        new_password: password,
      });
      setCurrent("");
      setPassword("");
      setShowCurrent(false);
      setShowPassword(false);
      setSuccess("비밀번호를 변경했습니다.");
    } catch (error) {
      setError((error as Error).message);
    } finally {
      setSaving(false);
    }
  }
  const controls = { ...props, busy: props.busy || saving };
  return (
    <div className="settings-groups">
      <SectionHeader title="광고주 설정" />
      <section className="settings-group">
        <h3>담당자 계정</h3>
        <div>
          <strong>{props.userName}</strong>
          <p className="small-muted">
            {props.contact.email || "이메일 계정"}으로 로그인 중입니다. 회사 정보와 담당자 계정은
            별도로 관리합니다.
          </p>
        </div>
      </section>
      <section className="settings-group">
        <h3>회사·크레딧</h3>
        <div className="form-actions">
          <Link className="button quiet" href="/console/company">
            광고주 정보 관리
          </Link>
          <Link className="button quiet" href="/console/credits">
            크레딧·충전 내역
          </Link>
        </div>
      </section>
      <section className="settings-group">
        <h3>비밀번호</h3>
        <form
          className="matching-form ph-no-capture"
          onSubmit={(event) => void changePassword(event)}
        >
          <div className="matching-label">
            <label htmlFor={`${passwordId}-current`}>현재 비밀번호</label>
            <div className="enrollment-password">
              <input
                id={`${passwordId}-current`}
                type={showCurrent ? "text" : "password"}
                autoComplete="current-password"
                value={current}
                onChange={(event) => setCurrent(event.target.value)}
                required
                disabled={controls.busy}
              />
              <button
                className="enrollment-link"
                type="button"
                disabled={controls.busy}
                aria-pressed={showCurrent}
                aria-label={showCurrent ? "현재 비밀번호 숨기기" : "현재 비밀번호 보기"}
                onClick={() => setShowCurrent(!showCurrent)}
              >
                {showCurrent ? "숨기기" : "보기"}
              </button>
            </div>
          </div>
          <div className="matching-label">
            <label htmlFor={`${passwordId}-new`}>새 비밀번호</label>
            <div className="enrollment-password">
              <input
                id={`${passwordId}-new`}
                type={showPassword ? "text" : "password"}
                autoComplete="new-password"
                minLength={8}
                maxLength={128}
                aria-describedby={`${passwordId}-hint`}
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                required
                disabled={controls.busy}
              />
              <button
                className="enrollment-link"
                type="button"
                disabled={controls.busy}
                aria-pressed={showPassword}
                aria-label={showPassword ? "새 비밀번호 숨기기" : "새 비밀번호 보기"}
                onClick={() => setShowPassword(!showPassword)}
              >
                {showPassword ? "숨기기" : "보기"}
              </button>
            </div>
            <p className="small-muted" id={`${passwordId}-hint`}>
              8자 이상으로, 흔한 조합이나 숫자로만 된 비밀번호는 피해 주세요. 이름·이메일과 비슷한
              비밀번호는 사용할 수 없습니다.
            </p>
          </div>
          {error ? <p role="alert">{error}</p> : null}
          {success ? <p role="status">{success}</p> : null}
          <button className="button quiet" disabled={controls.busy}>
            {saving ? "변경 중…" : "비밀번호 변경"}
          </button>
        </form>
      </section>
      <EmailNotifications {...controls} />
      <AccountActions {...controls} />
    </div>
  );
}
