"use client";

import { DisclosureSummary } from "./ui";

import { useUnsavedChanges } from "./use-unsaved-changes";
import { useState } from "react";
import { BusinessLogoField } from "./business-logo-field";
import { matchingApi } from "@/lib/matching-api";
import type { Business } from "@/lib/matching-api";
import {
  applicationErrors,
  phoneLabel,
  type ApplicationErrors,
  type BusinessApplication,
} from "@/lib/safety";
import { GateAccountActions } from "./gate-account";
import { BusinessFields } from "./business-fields";
import { enrollmentValidation } from "@/lib/enrollment-validation";
import { EnrollmentLayout, EnrollmentLegal } from "./enrollment-layout";
import { LandingIcon } from "./landing-parts";
import { useWorkspaceRefresh } from "./use-workspace-refresh";

export type WaitlistProfile = BusinessApplication & { contact_email: string };

/** 심사와 승인 안내는 운영진이 필수 담당자 번호로 직접 진행한다. */
export function AdvertiserWaitlistGate({
  business,
  csrf,
  busy,
  onSubmit,
  onRefresh,
  onLogout,
}: {
  business: Business;
  csrf: string;
  busy: boolean;
  onSubmit: (profile: WaitlistProfile) => Promise<boolean>;
  onRefresh: (signal?: AbortSignal) => Promise<void>;
  onLogout: () => void;
}) {
  const [logo, setLogo] = useState<File | null>(null);
  const [logoAuthority, setLogoAuthority] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [editing, setEditing] = useState(business.status !== "WAITLIST");
  const [profile, setProfile] = useState<BusinessApplication>({
    ...business,
    ...business.legal_verification,
  });
  const [email, setEmail] = useState(business.contact_email || business.login_email);
  const [errors, setErrors] = useState<ApplicationErrors>({});
  const [checking, setChecking] = useState(false);
  const [checked, setChecked] = useState(false);
  const [error, setError] = useState("");
  const dirty =
    (editing && Boolean(logo || logoAuthority)) ||
    (editing &&
      (["name", "website", "representative", "contact_phone"] as const).some(
        (key) => profile[key] !== business[key],
      )) ||
    (editing && email !== (business.contact_email || business.login_email));
  const protection = useUnsavedChanges(dirty, busy || uploading, undefined, () =>
    setEditing(false),
  );
  useWorkspaceRefresh(!editing && !busy && !uploading && !checking, onRefresh);

  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy || uploading) return;
    if (!business.logo_url && (!logo || !logoAuthority)) {
      setError("사용 권한이 있는 기업 로고를 등록해 주세요.");
      return;
    }
    const next = applicationErrors(profile);
    setErrors(next);
    if (Object.keys(next).length) {
      const form = event.currentTarget;
      requestAnimationFrame(() =>
        form.querySelector<HTMLInputElement>('[aria-invalid="true"]')?.focus(),
      );
      return;
    }
    setError("");
    try {
      if (!business.logo_url && logo) {
        setUploading(true);
        const data = new FormData();
        data.append("file", logo);
        data.append("payload", JSON.stringify({ logo_authority_confirmed: logoAuthority }));
        await matchingApi("business/profile/logo/", csrf, data);
      }
      if (await onSubmit({ ...profile, contact_email: email.trim() })) setEditing(false);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setUploading(false);
    }
  }
  async function refresh() {
    setChecking(true);
    setError("");
    try {
      await onRefresh();
      setChecked(true);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setChecking(false);
    }
  }
  const needsInfo = business.status === "NEEDS_INFO";
  return (
    <div className="ph-no-capture">
      <EnrollmentLayout
        role="business"
        step={editing ? 1 : 2}
        accountCreated
        headline={
          !editing
            ? ["신청이", "잘 접수됐어요"]
            : needsInfo
              ? ["조금만", "보완해 주세요"]
              : business.status === "WAITLIST"
                ? ["신청 정보를", "고칠 수 있어요"]
                : ["가입 완료!", "브랜드를 알려 주세요"]
        }
        lead={
          !editing
            ? "곧 운영진이 전화로 연락드려요."
            : needsInfo
              ? "보완하면 이어서 확인해요."
              : business.status === "WAITLIST"
                ? "저장하면 바로 반영돼요."
                : "확인을 마치면 인플루언서를 단가와 함께 볼 수 있어요."
        }
      >
        <span className={`enrollment-status${needsInfo ? " enrollment-status--warning" : ""}`}>
          {needsInfo
            ? "정보 보완 필요"
            : business.status === "UNVERIFIED"
              ? "광고주 정보 등록"
              : "광고주 확인 중"}
        </span>
        <h1>
          {editing
            ? needsInfo
              ? "이 정보만 확인해 주세요"
              : business.status === "WAITLIST"
                ? "신청 정보 수정"
                : "광고주 정보를 알려 주세요"
            : "운영진 연락을 기다려 주세요"}
        </h1>
        <p className="enrollment-description">
          {needsInfo
            ? "기존 신청에 필요한 내용을 보완하면 이어서 검토합니다."
            : editing
              ? "담당자 번호로 운영진이 직접 연락드려요."
              : "이 화면을 닫아도 신청은 그대로 유지돼요."}
        </p>
        {error ? (
          <div role="alert" className="notice">
            {error}
          </div>
        ) : null}
        {needsInfo && business.review_note ? (
          <div className="enrollment-review-note">
            <strong>운영진의 보완 요청</strong>
            <p className="preserve-text">{business.review_note}</p>
          </div>
        ) : null}
        {!editing ? (
          <>
            <div className="enrollment-receipt">
              <span>연락드릴 번호</span>
              <strong className="enrollment-phone">{phoneLabel(business.contact_phone)}</strong>
              <span>
                {business.name} · {business.representative}
              </span>
              {business.waitlist_requested_at ? (
                <small>
                  신청일{" "}
                  {new Date(business.waitlist_requested_at).toLocaleDateString("ko-KR", {
                    timeZone: "Asia/Seoul",
                  })}
                </small>
              ) : null}
            </div>
            <ol className="enrollment-timeline" aria-label="광고주 확인 진행">
              <li className="complete">
                <span aria-hidden="true">✓</span>
                <span>
                  <strong>신청 접수</strong>
                  <span className="visually-hidden"> 완료</span>
                </span>
              </li>
              <li aria-current="step">
                <span aria-hidden="true" />
                <span>
                  <strong>전화 확인</strong> · 담당자 번호로 연락드려요
                </span>
              </li>
              <li>
                <span aria-hidden="true" />
                <span>승인 후 인플루언서 탐색 시작</span>
              </li>
            </ol>
            <button
              type="button"
              className="button primary enrollment-primary"
              disabled={busy || checking}
              onClick={() => void refresh()}
            >
              {checking ? "확인 중…" : "진행 상태 확인"}
            </button>
            {checked ? (
              <p className="field-hint" role="status">
                방금 확인했어요. 운영진의 연락을 기다려 주세요.
              </p>
            ) : null}
            <div className="enrollment-secondary">
              <button
                type="button"
                className="enrollment-link"
                disabled={busy}
                onClick={() => {
                  setProfile(business);
                  setEmail(business.contact_email || business.login_email);
                  setEditing(true);
                }}
              >
                신청 정보·전화번호 수정
              </button>
            </div>
            <details className="enrollment-details">
              <DisclosureSummary>제출한 광고주 정보</DisclosureSummary>
              <dl className="detail-list">
                {[
                  ["광고주명", business.name],
                  ["광고주 사이트", business.website],
                  ["담당자", business.representative],
                  ["담당자 이메일", business.contact_email],
                ].map(([label, value]) => (
                  <div key={label}>
                    <dt>{label}</dt>
                    <dd className="preserve-text">{value}</dd>
                  </div>
                ))}
              </dl>
            </details>
          </>
        ) : (
          <form
            className="matching-form enrollment-form"
            onSubmit={submit}
            onInvalid={(event) => {
              const message = enrollmentValidation(event);
              if (message) setError(message);
            }}
          >
            {!business.logo_url ? (
              <BusinessLogoField
                file={logo}
                authority={logoAuthority}
                onFile={setLogo}
                onAuthority={setLogoAuthority}
                busy={busy || uploading}
              />
            ) : null}
            <BusinessFields
              value={profile}
              onChange={(value) => {
                setProfile(value);
                if (Object.keys(errors).length) setErrors(applicationErrors(value));
              }}
              errors={errors}
              busy={busy}
            />
            <label>
              담당자 이메일
              <input
                type="email"
                required
                autoComplete="email"
                maxLength={254}
                value={email}
                disabled={busy}
                onChange={(e) => setEmail(e.target.value)}
              />
            </label>
            <p className="action-consent">
              제출하면 광고주 확인과 전화 심사를 위한 광고주 정보·담당자 연락처 처리에 동의하는
              것으로 처리됩니다.
            </p>
            <EnrollmentLegal />
            <button
              className="button primary enrollment-primary"
              disabled={busy || uploading}
              type="submit"
            >
              {busy
                ? "저장 중…"
                : needsInfo
                  ? "수정하고 다시 제출"
                  : business.status === "WAITLIST"
                    ? "신청 정보 저장"
                    : "광고주 확인 신청"}
            </button>
            {business.status === "WAITLIST" ? (
              <button
                type="button"
                className="enrollment-link"
                disabled={busy}
                onClick={() =>
                  protection.request(() => {
                    setEditing(false);
                    setErrors({});
                  })
                }
              >
                수정 취소
              </button>
            ) : null}
          </form>
        )}
        {protection.dialog}
        <GateAccountActions csrf={csrf} busy={busy} onLogout={() => protection.request(onLogout)} />
      </EnrollmentLayout>
    </div>
  );
}

export function AdvertiserWelcome({
  business,
  busy,
  onStart,
  onLogout,
}: {
  business: Business;
  busy: boolean;
  onStart: (compose: boolean) => void;
  onLogout: () => void;
}) {
  return (
    <div className="ph-no-capture">
      <EnrollmentLayout
        role="business"
        step={3}
        accountCreated
        headline={["확인이", "끝났어요"]}
        lead="이제 단가를 보고 채널을 고를 수 있어요."
      >
        <span className="enrollment-burst" aria-hidden="true">
          <LandingIcon name="check" />
        </span>
        <span className="enrollment-status enrollment-status--success">광고주 확인 완료</span>
        <h1>이제 협업을 시작해 볼까요?</h1>
        <p className="enrollment-description">
          {business.name}의 이용 승인이 완료됐어요. PPL 단가가 공개된 인플루언서를 둘러보세요.
        </p>
        <button
          type="button"
          className="button primary enrollment-primary"
          disabled={busy}
          onClick={() => onStart(false)}
        >
          {busy ? "준비 중…" : "인플루언서 탐색하기"}
        </button>
        <div className="enrollment-secondary">
          <button
            type="button"
            className="enrollment-link"
            disabled={busy}
            onClick={() => onStart(true)}
          >
            광고주 정보 확인하기
          </button>
          <button type="button" className="enrollment-link" disabled={busy} onClick={onLogout}>
            로그아웃
          </button>
        </div>
      </EnrollmentLayout>
    </div>
  );
}
