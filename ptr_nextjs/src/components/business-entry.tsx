"use client";

import { useEffect, useRef, useState } from "react";
import { ApiError } from "@/lib/creator-api";
import { matchingApi, type BusinessSession } from "@/lib/matching-api";
import { applicationErrors, EMPTY_APPLICATION, type ApplicationErrors } from "@/lib/safety";
import { BusinessFields } from "./business-fields";
import { enrollmentValidation } from "@/lib/enrollment-validation";
import { BusinessLogoField } from "./business-logo-field";
import { LegalSignup } from "./legal-signup";
import { signupAcceptances } from "@/lib/legal";
import { EnrollmentLayout, EnrollmentLegal } from "./enrollment-layout";
import { useUrlTab } from "./use-url-tab";
import { useWorkspaceRefresh } from "./use-workspace-refresh";

const MODES = ["signup", "login", "reset", "verify"];

/** 계정·광고주 신청을 한 번에 제출하고 인증 후 같은 신청으로 이어간다. */
export function BusinessEntry({
  csrf,
  unified = false,
  mainHomeUrl,
  enrollment,
  notice,
}: {
  csrf: string;
  unified?: boolean;
  mainHomeUrl?: string;
  enrollment?: BusinessSession["pending_enrollment"];
  notice?: string;
}) {
  const [logo, setLogo] = useState<File | null>(null);
  const [logoAuthority, setLogoAuthority] = useState(false);
  const [mode, setMode] = useUrlTab(
    "auth",
    MODES,
    notice === "EMAIL_VERIFIED"
      ? "login"
      : enrollment || notice === "INVALID_VERIFY_LINK"
        ? "verify"
        : "signup",
  );
  const [pending, setPending] = useState(enrollment);
  const [email, setEmail] = useState(enrollment?.email || "");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [application, setApplication] = useState(EMPTY_APPLICATION);
  const [errors, setErrors] = useState<ApplicationErrors>({});
  const [busy, setBusy] = useState(false);
  const [editingEmail, setEditingEmail] = useState(false);
  const [error, setError] = useState("");
  const [info, setInfo] = useState("");
  const [cooldown, setCooldown] = useState(0);
  const resuming = useRef(false);
  const formRef = useRef<HTMLFormElement>(null);
  const headingRef = useRef<HTMLHeadingElement>(null);

  useEffect(() => {
    setError("");
    setInfo("");
    setPassword("");
    setShowPassword(false);
    setEditingEmail(false);
  }, [mode]);
  useEffect(() => {
    if (!cooldown) return;
    const timer = window.setTimeout(() => setCooldown((value) => Math.max(0, value - 1)), 1000);
    return () => window.clearTimeout(timer);
  }, [cooldown]);

  async function checkEmail(signal?: AbortSignal, manual = false) {
    if (resuming.current) return;
    try {
      const me = await matchingApi<BusinessSession>(
        "business/auth/me/",
        undefined,
        undefined,
        signal,
      );
      if (signal?.aborted) return;
      if (me.user) {
        resuming.current = true;
        window.location.assign("/");
        return;
      }
      setPending(me.pending_enrollment);
      if (me.pending_enrollment?.email_verified) {
        resuming.current = true;
        try {
          const result = await matchingApi<{ stamp_url: string }>(
            "business/auth/enrollment/continue/",
            me.csrf_token,
            {},
          );
          window.location.assign(result.stamp_url);
        } catch (e) {
          resuming.current = false;
          throw e;
        }
      } else if (manual)
        setInfo("아직 이메일 확인이 완료되지 않았어요. 메일의 인증 링크를 눌러 주세요.");
    } catch (e) {
      if (!signal?.aborted && manual) setError((e as Error).message);
    }
  }
  useWorkspaceRefresh(mode === "verify" && !editingEmail && !busy, checkEmail);

  function switchMode(next: string) {
    if (busy) return;
    setMode(next);
    requestAnimationFrame(() => headingRef.current?.focus());
  }

  async function resend() {
    if (busy || cooldown || !pending) return;
    setBusy(true);
    setError("");
    try {
      await matchingApi("business/auth/verify-email/resend/", csrf, { email: pending.email });
      setInfo("인증 메일을 다시 보냈습니다.");
      setCooldown(60);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (busy) return;
    if (mode === "signup") {
      if (!logo || !logoAuthority) {
        setError("사용 권한이 있는 기업 로고를 등록해 주세요.");
        return;
      }
      const next = applicationErrors(application);
      setErrors(next);
      if (Object.keys(next).length) {
        requestAnimationFrame(() =>
          formRef.current?.querySelector<HTMLInputElement>('[aria-invalid="true"]')?.focus(),
        );
        return;
      }
    }
    setBusy(true);
    setError("");
    setInfo("");
    try {
      if (mode === "login") {
        const result = await matchingApi<{ stamp_url: string }>("business/auth/login/", csrf, {
          email: email.trim(),
          password,
        });
        window.location.assign(result.stamp_url);
      } else if (mode === "signup") {
        const data = new FormData();
        data.append(
          "payload",
          JSON.stringify({
            email: email.trim(),
            password,
            application,
            legal_acceptances: signupAcceptances(),
            logo_authority_confirmed: logoAuthority,
          }),
        );
        data.append("file", logo!);
        await matchingApi("business/auth/signup/", csrf, data);
        setPending({ email: email.trim().toLowerCase(), email_verified: false });
        setMode("verify");
        setCooldown(60);
      } else if (mode === "verify" && editingEmail) {
        await matchingApi("business/auth/enrollment/email/", csrf, {
          email: email.trim(),
          password,
        });
        setPending({ email: email.trim().toLowerCase(), email_verified: false });
        setEditingEmail(false);
        setPassword("");
        setCooldown(60);
        setInfo("수정한 주소로 인증 메일을 보냈습니다. 이전 링크는 사용할 수 없습니다.");
      } else {
        const path =
          mode === "verify"
            ? "business/auth/verify-email/resend/"
            : "business/auth/password-reset/";
        await matchingApi(path, csrf, { email: email.trim() });
        setInfo(
          mode === "verify"
            ? "인증 메일을 다시 보냈습니다."
            : "비밀번호 재설정 메일을 보냈습니다. 메일의 링크를 눌러 주세요.",
        );
        setCooldown(60);
      }
    } catch (e) {
      const code = e instanceof ApiError ? e.code : "";
      if (code === "EMAIL_NOT_VERIFIED") {
        setPending({ email: email.trim().toLowerCase(), email_verified: false });
        setMode("verify");
      } else if (code === "PASSWORD_SETUP_REQUIRED") setInfo((e as Error).message);
      else setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const signup = mode === "signup";
  const verify = mode === "verify";
  const titles: Record<string, string> = {
    signup: "광고주로 시작하기",
    login: "광고주 로그인",
    reset: "비밀번호 찾기",
    verify: editingEmail ? "이메일 주소 수정" : "메일함을 확인해 주세요",
  };
  const descriptions: Record<string, string> = {
    signup: "광고주 정보를 확인한 뒤 협업을 시작할 수 있어요.",
    login: "신청 중이던 단계부터 이어서 시작해요.",
    reset: "가입한 이메일로 재설정 링크를 보내드려요.",
    verify: editingEmail
      ? "가입한 비밀번호를 입력하면 주소를 수정할 수 있어요."
      : "이메일을 확인하면 광고주 심사가 시작됩니다. 제출한 광고주 정보는 다시 입력하지 않아도 돼요.",
  };
  if (unified && !pending)
    return (
      <EnrollmentLayout role="business" step={0} compact>
        <h1>포투런 시작하기</h1>
        <p>카카오 또는 이메일로 로그인하고 가입하세요.</p>
        <a className="button primary" href={mainHomeUrl}>
          로그인 · 가입하기
        </a>
      </EnrollmentLayout>
    );
  return (
    <div className="ph-no-capture">
      <EnrollmentLayout
        role="business"
        step={verify ? 1 : 0}
        compact={mode === "login" || mode === "reset"}
      >
        <h1 ref={headingRef} tabIndex={-1}>
          {titles[mode]}
        </h1>
        <p className="enrollment-description">{descriptions[mode]}</p>
        {error ? (
          <div role="alert" className="notice">
            {error}
          </div>
        ) : null}
        {info ? (
          <div role="status" className="success-notice">
            {info}
          </div>
        ) : null}
        {verify && !pending ? (
          <p className="field-hint">
            이 브라우저에서 이어갈 신청을 찾지 못했어요. 가입 이메일로 인증 메일을 다시 받거나,
            인증을 마쳤다면 로그인해 주세요.
          </p>
        ) : null}
        {verify && pending && !editingEmail ? (
          <>
            <div className="enrollment-receipt">
              <span>인증 메일을 보낸 주소</span>
              <strong>{pending.email}</strong>
            </div>
            <button
              type="button"
              className="button primary enrollment-primary"
              disabled={busy}
              onClick={() => void checkEmail(undefined, true)}
            >
              이메일 확인 완료했어요
            </button>
            <div className="enrollment-secondary">
              <button
                type="button"
                className="enrollment-link"
                disabled={busy || cooldown > 0}
                onClick={() => void resend()}
              >
                {cooldown ? `${cooldown}초 후 재발송` : "인증 메일 다시 보내기"}
              </button>
              <button
                type="button"
                className="enrollment-link"
                disabled={busy}
                onClick={() => {
                  setEmail(pending.email);
                  setEditingEmail(true);
                  setInfo("");
                }}
              >
                이메일 수정
              </button>
            </div>
            <p className="field-hint">
              메일이 보이지 않으면 스팸함도 확인해 주세요. 다른 기기에서 인증했다면 이 화면에서
              이어갈 수 있어요.
            </p>
          </>
        ) : (
          <form
            ref={formRef}
            className="matching-form enrollment-form"
            onSubmit={submit}
            onInvalid={(event) => {
              const message = enrollmentValidation(event);
              if (message) setError(message);
            }}
          >
            <fieldset className="enrollment-fieldset">
              {signup ? <legend>계정 정보</legend> : null}
              <label htmlFor="business-email">
                {editingEmail ? "새 이메일" : "이메일"}
                <input
                  id="business-email"
                  name="email"
                  type="email"
                  required
                  autoComplete="email"
                  autoCapitalize="none"
                  spellCheck={false}
                  maxLength={254}
                  value={email}
                  disabled={busy}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="name@company.com"
                />
              </label>
              {signup || mode === "login" || editingEmail ? (
                <label htmlFor="business-password">
                  비밀번호
                  <div className="enrollment-password">
                    <input
                      id="business-password"
                      aria-label="비밀번호"
                      name="password"
                      type={showPassword ? "text" : "password"}
                      required
                      autoComplete={signup ? "new-password" : "current-password"}
                      minLength={signup ? 8 : undefined}
                      maxLength={128}
                      value={password}
                      disabled={busy}
                      onChange={(e) => setPassword(e.target.value)}
                      aria-describedby={signup ? "business-password-hint" : undefined}
                    />
                    <button
                      type="button"
                      className="enrollment-link"
                      aria-label={showPassword ? "비밀번호 숨기기" : "비밀번호 보기"}
                      aria-pressed={showPassword}
                      onClick={() => setShowPassword((value) => !value)}
                    >
                      {showPassword ? "숨기기" : "보기"}
                    </button>
                  </div>
                  {signup ? (
                    <small id="business-password-hint" className="field-hint">
                      8자 이상, 흔한 조합을 피해 입력해 주세요.
                    </small>
                  ) : null}
                </label>
              ) : null}
              {mode === "login" ? (
                <button
                  type="button"
                  className="enrollment-link enrollment-forgot"
                  disabled={busy}
                  onClick={() => switchMode("reset")}
                >
                  비밀번호 찾기
                </button>
              ) : null}
            </fieldset>
            {signup ? (
              <>
                <BusinessFields
                  value={application}
                  onChange={(value) => {
                    setApplication(value);
                    if (Object.keys(errors).length) setErrors(applicationErrors(value));
                  }}
                  errors={errors}
                  busy={busy}
                />
                <p className="field-hint">담당자 이메일은 가입 이메일을 사용합니다.</p>
                <BusinessLogoField
                  file={logo}
                  authority={logoAuthority}
                  onFile={setLogo}
                  onAuthority={setLogoAuthority}
                  busy={busy}
                />
                <LegalSignup />
              </>
            ) : null}
            <EnrollmentLegal />
            <button
              className="button primary enrollment-primary"
              disabled={busy || ((mode === "reset" || (verify && !editingEmail)) && cooldown > 0)}
              type="submit"
            >
              {busy
                ? "처리 중…"
                : signup
                  ? "가입 및 광고주 확인 신청"
                  : mode === "login"
                    ? "로그인"
                    : editingEmail
                      ? "주소 수정하고 인증 메일 보내기"
                      : cooldown
                        ? `${cooldown}초 후 다시 발송`
                        : verify
                          ? "인증 메일 다시 보내기"
                          : "재설정 메일 보내기"}
            </button>
            {editingEmail ? (
              <button
                type="button"
                className="enrollment-link"
                disabled={busy}
                onClick={() => {
                  setEditingEmail(false);
                  setEmail(pending?.email || email);
                  setPassword("");
                }}
              >
                취소
              </button>
            ) : null}
          </form>
        )}
        <div className="enrollment-switch">
          {signup ? (
            <>
              이미 가입하셨나요?{" "}
              <button
                type="button"
                className="enrollment-link"
                disabled={busy}
                onClick={() => switchMode("login")}
              >
                로그인
              </button>
            </>
          ) : mode === "login" ? (
            <>
              처음이신가요?{" "}
              <button
                type="button"
                className="enrollment-link"
                disabled={busy}
                onClick={() => switchMode("signup")}
              >
                광고주로 시작하기
              </button>
            </>
          ) : (
            <button
              type="button"
              className="enrollment-link"
              disabled={busy}
              onClick={() => switchMode("login")}
            >
              로그인으로 돌아가기
            </button>
          )}
        </div>
      </EnrollmentLayout>
    </div>
  );
}
