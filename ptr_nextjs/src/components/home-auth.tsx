"use client";

import { useEffect, useRef, useState } from "react";
import { signupAcceptances } from "@/lib/legal";
import { LegalSignup } from "./legal-signup";

type Destination = { role: "creator" | "business"; url: string };
type Stage =
  | "entry"
  | "password"
  | "email_code"
  | "create_password"
  | "role"
  | "signup"
  | "reset"
  | "new_password"
  | "authenticated";
type AuthState = {
  step?: Stage;
  email?: string;
  phone?: string;
  role?: string;
  phone_verified?: boolean;
  phone_sent?: boolean;
  email_retry_after?: number;
  phone_retry_after?: number;
  email_expires_in?: number;
  phone_expires_in?: number;
  csrf_token?: string;
  destinations?: Destination[];
  pending?: AuthState | null;
  kakao_configured?: boolean;
  sms_configured?: boolean;
};
const TITLES: Record<Stage, string> = {
  entry: "포투런 시작하기",
  password: "비밀번호 입력",
  email_code: "이메일을 확인해 주세요",
  create_password: "비밀번호 만들기",
  role: "어떤 역할로 시작하시나요?",
  signup: "가입을 마무리해 주세요",
  reset: "비밀번호 재설정",
  new_password: "새 비밀번호 설정",
  authenticated: "콘솔로 이동합니다",
};
const EMPTY_TIMERS = { emailRetry: 0, phoneRetry: 0, emailExpiry: 0, phoneExpiry: 0 };
const secondsLeft = (deadline: number, now: number) =>
  Math.max(0, Math.ceil((deadline - now) / 1000));
const codeTime = (seconds: number) =>
  `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;

export function HomeAuth({ notice }: { notice?: string }) {
  const [step, setStep] = useState<Stage>("entry");
  const [csrf, setCsrf] = useState("");
  const [kakao, setKakao] = useState(false);
  const [sms, setSms] = useState(false);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [code, setCode] = useState("");
  const [phone, setPhone] = useState("");
  const [phoneCode, setPhoneCode] = useState("");
  const [phoneSent, setPhoneSent] = useState(false);
  const [phoneVerified, setPhoneVerified] = useState(false);
  const [role, setRole] = useState("");
  const [destinations, setDestinations] = useState<Destination[]>([]);
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [retry, setRetry] = useState(0);
  const [error, setError] = useState(
    notice ? "로그인을 완료하지 못했습니다. 다시 시도해 주세요." : "",
  );
  const [info, setInfo] = useState("");
  const [timers, setTimers] = useState(EMPTY_TIMERS);
  const [now, setNow] = useState(0);
  const heading = useRef<HTMLHeadingElement>(null);
  const running = useRef(false);

  function apply(state: AuthState) {
    if (state.csrf_token) setCsrf(state.csrf_token);
    if (state.destinations?.length) {
      setDestinations(state.destinations);
      setStep("authenticated");
      if (state.destinations.length === 1) window.location.assign(state.destinations[0].url);
      return;
    }
    if (state.step) setStep(state.step);
    if (state.email !== undefined) setEmail(state.email);
    if (state.phone !== undefined) setPhone(state.phone.replace(/^\+82/, "0"));
    if (state.role !== undefined) setRole(state.role);
    if (state.phone_verified !== undefined) setPhoneVerified(state.phone_verified);
    if (state.phone_sent !== undefined) setPhoneSent(state.phone_sent);
    const at = Date.now();
    setNow(at);
    setTimers({
      emailRetry: at + (state.email_retry_after || 0) * 1000,
      phoneRetry: at + (state.phone_retry_after || 0) * 1000,
      emailExpiry: at + (state.email_expires_in || 0) * 1000,
      phoneExpiry: at + (state.phone_expires_in || 0) * 1000,
    });
  }

  async function api(path: string, data: object): Promise<AuthState> {
    const controller = new AbortController();
    const timeout = window.setTimeout(() => controller.abort(), 20000);
    try {
      const response = await fetch(`/api/entry/${path}/`, {
        method: "POST",
        credentials: "same-origin",
        cache: "no-store",
        headers: { "Content-Type": "application/json", "X-CSRFToken": csrf },
        body: JSON.stringify(data),
        signal: controller.signal,
      });
      const result = await response.json().catch(() => ({}));
      if (!response.ok)
        throw new Error(
          result.detail || "요청을 완료하지 못했습니다. 화면을 새로고침하고 다시 시도해 주세요.",
        );
      return result;
    } catch (e) {
      if (e instanceof Error && e.name === "AbortError")
        throw new Error("응답이 지연되고 있습니다. 잠시 후 다시 시도해 주세요.");
      throw e;
    } finally {
      window.clearTimeout(timeout);
    }
  }

  useEffect(() => {
    const controller = new AbortController();
    const timeout = window.setTimeout(() => {
      setError("로그인 화면 응답이 지연되고 있습니다. 다시 불러와 주세요.");
      setLoading(false);
      controller.abort();
    }, 15000);
    fetch("/api/entry/me/", {
      cache: "no-store",
      credentials: "same-origin",
      signal: controller.signal,
    })
      .then(async (response) => {
        if (!response.ok) throw new Error("로그인 화면을 불러오지 못했습니다. 다시 시도해 주세요.");
        return response.json() as Promise<AuthState>;
      })
      .then((state) => {
        if (controller.signal.aborted) return;
        setCsrf(state.csrf_token || "");
        setKakao(Boolean(state.kakao_configured));
        setSms(Boolean(state.sms_configured));
        apply(state.destinations?.length ? state : state.pending || {});
      })
      .catch((e) => {
        if (!controller.signal.aborted) setError(e.message);
      })
      .finally(() => {
        window.clearTimeout(timeout);
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => {
      window.clearTimeout(timeout);
      controller.abort();
    };
  }, [retry]);
  useEffect(() => {
    heading.current?.focus();
  }, [step]);
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);

  async function run(action: () => Promise<void>) {
    if (running.current) return;
    running.current = true;
    setBusy(true);
    setError("");
    setInfo("");
    try {
      await action();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      running.current = false;
      setBusy(false);
    }
  }
  async function restart() {
    await run(async () => {
      const state = await api("restart", {});
      setCsrf(state.csrf_token || "");
      setStep("entry");
      setPassword("");
      setCode("");
      setPhone("");
      setPhoneCode("");
      setPhoneVerified(false);
      setPhoneSent(false);
      setRole("");
      setTimers(EMPTY_TIMERS);
    });
  }
  async function submit(event: React.FormEvent) {
    event.preventDefault();
    await run(async () => {
      const routes: Partial<Record<Stage, [string, object]>> = {
        entry: ["email/start", { email }],
        password: ["email", { email, password }],
        email_code: ["email/verify", { code }],
        create_password: ["email/password", { password }],
        reset: ["password-reset", { email }],
        new_password: ["password-reset/confirm", { password }],
        role: ["role", { role }],
        signup: ["complete", { phone, legal_acceptances: signupAcceptances() }],
      };
      const route = routes[step];
      if (!route) return;
      apply(await api(...route));
      setPassword("");
      setShowPassword(false);
      setCode("");
    });
  }
  const disabled = busy || loading || !csrf;
  const passwordStep = ["password", "create_password", "new_password"].includes(step);
  const emailRetry = secondsLeft(timers.emailRetry, now);
  const phoneRetry = secondsLeft(timers.phoneRetry, now);
  const emailExpiry = secondsLeft(timers.emailExpiry, now);
  const phoneExpiry = secondsLeft(timers.phoneExpiry, now);
  const description =
    step === "entry"
      ? "로그인과 회원가입을 한 번에"
      : step === "password"
        ? "가입한 계정의 비밀번호를 입력해 주세요."
        : step === "create_password" || step === "new_password"
          ? "8자 이상, 흔한 조합을 피해 입력해 주세요."
          : step === "email_code"
            ? "이메일로 보낸 6자리 인증번호를 입력해 주세요."
            : step === "role"
              ? "선택한 역할에 맞는 콘솔로 안내해 드려요."
              : step === "signup"
                ? "휴대폰 인증과 필수 확인을 마치면 가입이 완료됩니다."
                : step === "reset"
                  ? "가입한 이메일에 인증번호를 보내드려요."
                  : "이용할 콘솔을 선택해 주세요.";
  return (
    <section
      className="home-auth enrollment-panel ph-no-capture"
      aria-labelledby="home-auth-title"
      aria-busy={busy || loading}
    >
      {step === "role" || step === "signup" ? (
        <p className="enrollment-eyebrow">
          {step === "role" ? "1 / 2 · 역할 선택" : "2 / 2 · 가입 확인"}
        </p>
      ) : null}
      <h2 id="home-auth-title" ref={heading} tabIndex={-1}>
        {TITLES[step]}
      </h2>
      <p className="enrollment-description">{description}</p>
      {passwordStep || step === "email_code" ? (
        <p className="home-auth-identity">
          <span>{email}</span>
          <button
            className="enrollment-link"
            type="button"
            disabled={disabled}
            onClick={() => void restart()}
          >
            이메일 변경
          </button>
        </p>
      ) : null}
      {error ? (
        <p className="notice" role="alert">
          {error}
        </p>
      ) : null}
      {info ? (
        <p className="success-notice" role="status">
          {info}
        </p>
      ) : null}
      {loading ? (
        <p role="status">로그인 상태를 확인하고 있습니다…</p>
      ) : !csrf ? (
        <button
          className="button quiet"
          type="button"
          onClick={() => {
            setError("");
            setLoading(true);
            setRetry((value) => value + 1);
          }}
        >
          다시 불러오기
        </button>
      ) : null}
      {step === "entry" ? (
        <>
          <form
            method="post"
            action="/api/entry/kakao/start/"
            onSubmit={(event) => {
              if (running.current) {
                event.preventDefault();
                return;
              }
              running.current = true;
              setBusy(true);
            }}
          >
            <input type="hidden" name="csrfmiddlewaretoken" value={csrf} />
            <button className="button kakao-button" type="submit" disabled={disabled || !kakao}>
              카카오로 계속하기
            </button>
            {!loading && !kakao ? (
              <p className="field-hint">카카오 로그인을 준비 중입니다.</p>
            ) : null}
          </form>
          <p className="home-auth-divider">또는</p>
        </>
      ) : null}
      {step !== "authenticated" ? (
        <form className="matching-form enrollment-form" onSubmit={(event) => void submit(event)}>
          {step === "entry" || step === "reset" ? (
            <label htmlFor="entry-email">
              이메일 주소
              <input
                id="entry-email"
                type="email"
                name="email"
                autoComplete="email"
                autoCapitalize="none"
                spellCheck={false}
                placeholder="name@example.com"
                required
                maxLength={254}
                value={email}
                disabled={disabled}
                onChange={(event) => setEmail(event.target.value)}
              />
            </label>
          ) : null}
          {passwordStep ? (
            <div>
              <input
                type="email"
                name="username"
                autoComplete="username"
                value={email}
                readOnly
                hidden
              />
              <label htmlFor="entry-password">
                {step === "password" ? "비밀번호" : "새 비밀번호"}
              </label>
              <div className="enrollment-password">
                <input
                  id="entry-password"
                  type={showPassword ? "text" : "password"}
                  name="password"
                  autoComplete={step === "password" ? "current-password" : "new-password"}
                  required
                  maxLength={128}
                  minLength={step === "password" ? undefined : 8}
                  value={password}
                  disabled={disabled}
                  onChange={(event) => setPassword(event.target.value)}
                />
                <button
                  className="enrollment-link"
                  type="button"
                  disabled={disabled}
                  aria-pressed={showPassword}
                  aria-label={showPassword ? "비밀번호 숨기기" : "비밀번호 보기"}
                  onClick={() => setShowPassword(!showPassword)}
                >
                  {showPassword ? "숨기기" : "보기"}
                </button>
              </div>
            </div>
          ) : null}
          {step === "email_code" ? (
            <>
              <label htmlFor="entry-email-code">
                이메일 인증번호
                <input
                  id="entry-email-code"
                  name="email_code"
                  inputMode="numeric"
                  autoComplete="one-time-code"
                  pattern="[0-9]{6}"
                  maxLength={6}
                  required
                  value={code}
                  disabled={disabled}
                  onChange={(event) => setCode(event.target.value.replace(/\D/g, ""))}
                  aria-describedby="email-code-expiry"
                />
              </label>
              <p id="email-code-expiry" className="field-hint">
                {emailExpiry
                  ? `유효시간 ${codeTime(emailExpiry)}`
                  : "인증번호가 만료됐습니다. 다시 받아 주세요."}
              </p>
            </>
          ) : null}
          {step === "role" ? (
            <fieldset className="enrollment-fieldset">
              <legend className="visually-hidden">이용할 역할</legend>
              <div className="home-auth-roles">
                {(
                  [
                    ["creator", "인플루언서", "광고 협업을 받고 싶어요"],
                    ["business", "광고주", "인플루언서를 찾고 싶어요"],
                  ] as const
                ).map(([value, label, detail]) => (
                  <label key={value}>
                    <input
                      type="radio"
                      name="role"
                      value={value}
                      required
                      checked={role === value}
                      disabled={disabled}
                      onChange={() => setRole(value)}
                    />
                    <span>
                      <strong>{label}</strong>
                      <small>{detail}</small>
                    </span>
                  </label>
                ))}
              </div>
            </fieldset>
          ) : null}
          {step === "signup" ? (
            <>
              <p className="home-auth-identity">
                <span>{role === "creator" ? "인플루언서" : "광고주"}로 가입</span>
                <button
                  className="enrollment-link"
                  type="button"
                  disabled={disabled}
                  onClick={() => {
                    setStep("role");
                    setError("");
                    setInfo("");
                  }}
                >
                  역할 변경
                </button>
              </p>
              <label htmlFor="entry-phone">
                휴대폰 번호
                <input
                  id="entry-phone"
                  type="tel"
                  name="phone"
                  autoComplete="tel"
                  placeholder="010-1234-5678"
                  maxLength={16}
                  required
                  value={phone}
                  disabled={disabled || phoneVerified || phoneSent}
                  onChange={(event) => setPhone(event.target.value)}
                />
              </label>
              {phoneVerified ? (
                <p className="success-notice" role="status">
                  휴대폰 인증 완료
                </p>
              ) : (
                <>
                  <p className="field-hint">
                    계정 확인을 위해 인증 문자를 보내드립니다.{" "}
                    <a href="/privacy" target="_blank" rel="noreferrer">
                      휴대폰 정보 처리 안내
                    </a>
                  </p>
                  {phoneSent ? (
                    <>
                      <label htmlFor="entry-phone-code">
                        문자 인증번호
                        <input
                          id="entry-phone-code"
                          name="phone_code"
                          inputMode="numeric"
                          autoComplete="one-time-code"
                          maxLength={6}
                          value={phoneCode}
                          disabled={disabled}
                          onChange={(event) => setPhoneCode(event.target.value.replace(/\D/g, ""))}
                          aria-describedby="phone-code-expiry"
                        />
                      </label>
                      <p id="phone-code-expiry" className="field-hint">
                        {phoneExpiry
                          ? `유효시간 ${codeTime(phoneExpiry)}`
                          : "인증번호가 만료됐습니다. 다시 받아 주세요."}
                      </p>
                      <button
                        type="button"
                        className="button quiet"
                        disabled={disabled || !/^\d{6}$/.test(phoneCode) || !phoneExpiry}
                        onClick={() =>
                          void run(async () => {
                            apply(await api("phone/verify", { code: phoneCode }));
                            setPhoneCode("");
                          })
                        }
                      >
                        인증번호 확인
                      </button>
                    </>
                  ) : null}
                  <button
                    type="button"
                    className={phoneSent ? "enrollment-link" : "button quiet"}
                    disabled={disabled || !sms || phoneRetry > 0 || !phone}
                    onClick={() =>
                      void run(async () => {
                        apply(await api("phone/send", { phone }));
                        setPhoneCode("");
                        setInfo("인증 문자를 요청했습니다. 받은 번호를 입력해 주세요.");
                      })
                    }
                  >
                    {phoneRetry
                      ? `${phoneRetry}초 후 재발송`
                      : phoneSent
                        ? "인증번호 다시 받기"
                        : "문자 인증번호 받기"}
                  </button>
                  {!sms ? (
                    <p className="notice" role="status">
                      휴대폰 인증을 준비 중입니다. 준비가 끝나면 가입을 완료할 수 있습니다.
                    </p>
                  ) : null}
                </>
              )}
              {phoneSent || phoneVerified ? (
                <button
                  className="enrollment-link"
                  type="button"
                  disabled={disabled}
                  onClick={() => {
                    setPhoneSent(false);
                    setPhoneVerified(false);
                    setPhoneCode("");
                    setInfo("");
                  }}
                >
                  번호 수정
                </button>
              ) : null}
              <LegalSignup />
              <p className="field-hint">
                {role === "business"
                  ? "기업 정보와 로고는 가입 후 광고주 확인 단계에서 등록합니다."
                  : "YouTube 채널 연결과 협업 조건은 가입 후 등록합니다."}
              </p>
            </>
          ) : null}
          <button
            className="button primary enrollment-primary"
            disabled={
              disabled ||
              (step === "signup" && !phoneVerified) ||
              (step === "role" && !role) ||
              (step === "email_code" && !emailExpiry)
            }
            type="submit"
          >
            {busy
              ? "처리 중…"
              : step === "entry"
                ? "이메일로 계속하기"
                : step === "password"
                  ? "로그인"
                  : step === "reset"
                    ? "인증번호 받기"
                    : step === "new_password"
                      ? "비밀번호 변경하고 로그인"
                      : step === "email_code"
                        ? "이메일 인증 확인"
                        : step === "signup"
                          ? "가입 완료"
                          : "계속하기"}
          </button>
          {step === "password" ? (
            <button
              className="enrollment-link"
              type="button"
              disabled={disabled}
              onClick={() => {
                setStep("reset");
                setPassword("");
                setError("");
              }}
            >
              비밀번호 찾기
            </button>
          ) : null}
          {step === "email_code" ? (
            <button
              className="enrollment-link"
              type="button"
              disabled={disabled || emailRetry > 0}
              onClick={() =>
                void run(async () => {
                  apply(await api("email/resend", {}));
                  setInfo("최근 받은 인증번호를 입력해 주세요.");
                })
              }
            >
              {emailRetry ? `${emailRetry}초 후 재발송` : "인증번호 다시 받기"}
            </button>
          ) : null}
        </form>
      ) : (
        destinations.map((destination) => (
          <a key={destination.role} className="button primary" href={destination.url}>
            {destination.role === "creator" ? "인플루언서" : "광고주"} 콘솔로 이동
          </a>
        ))
      )}
      {step !== "entry" ? (
        <button
          className="enrollment-link home-auth-back"
          type="button"
          disabled={disabled}
          onClick={() => void restart()}
        >
          처음으로 돌아가기
        </button>
      ) : null}
      <p className="enrollment-legal">
        <a href="/terms">이용약관</a> · <a href="/privacy">개인정보처리방침</a>
      </p>
    </section>
  );
}
