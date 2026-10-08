"use client";
import Link from "next/link";
import { useState, type FormEvent } from "react";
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
        <form onSubmit={(event) => void changePassword(event)}>
          <label>
            현재 비밀번호
            <input
              type="password"
              autoComplete="current-password"
              value={current}
              onChange={(event) => setCurrent(event.target.value)}
              required
              disabled={controls.busy}
            />
          </label>
          <label>
            새 비밀번호
            <input
              type="password"
              autoComplete="new-password"
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              required
              disabled={controls.busy}
            />
          </label>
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
