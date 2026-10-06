"use client";
import { useId, useState, type InvalidEvent } from "react";
import { signupAcceptances, type SignupDocument } from "@/lib/legal";
export function LegalSignup({
  documents = ["age", "terms"],
}: {
  documents?: readonly SignupDocument[];
}) {
  const id = useId();
  const [errors, setErrors] = useState({ age: false, terms: false });
  function invalid(event: InvalidEvent<HTMLInputElement>, document: SignupDocument) {
    event.preventDefault();
    setErrors((current) => ({ ...current, [document]: true }));
    const first = event.currentTarget.form?.querySelector<HTMLInputElement>("input:invalid");
    if (first?.type !== "file") first?.focus();
  }
  return (
    <fieldset className="enrollment-fieldset legal-signup">
      <legend>가입 확인</legend>
      {documents.includes("age") ? (
        <div className="legal-signup-field">
          <label>
            <input
              type="checkbox"
              className="check"
              required
              name="age_confirmed"
              aria-invalid={errors.age || undefined}
              aria-describedby={errors.age ? `${id}-age-error` : undefined}
              onInvalid={(event) => invalid(event, "age")}
              onChange={() => setErrors((current) => ({ ...current, age: false }))}
            />
            <span>만 14세 이상입니다.</span>
          </label>
          {errors.age ? (
            <p className="field-error" id={`${id}-age-error`} role="alert">
              만 14세 이상인지 확인해 주세요.
            </p>
          ) : null}
        </div>
      ) : null}
      {documents.includes("terms") ? (
        <div className="legal-signup-field">
          <label>
            <input
              type="checkbox"
              className="check"
              required
              name="terms_accepted"
              aria-invalid={errors.terms || undefined}
              aria-describedby={errors.terms ? `${id}-terms-error` : undefined}
              onInvalid={(event) => invalid(event, "terms")}
              onChange={() => setErrors((current) => ({ ...current, terms: false }))}
            />
            <span>
              <a href="/terms" target="_blank" rel="noreferrer">
                이용약관
              </a>
              을 읽고 수락합니다.
            </span>
          </label>
          {errors.terms ? (
            <p className="field-error" id={`${id}-terms-error`} role="alert">
              이용약관을 확인하고 동의해 주세요.
            </p>
          ) : null}
        </div>
      ) : null}
      <p className="small-muted">
        계정·연락처 처리 목적과 기간은{" "}
        <a href="/privacy" target="_blank" rel="noreferrer">
          개인정보처리방침
        </a>
        에서 확인할 수 있습니다. 선택적 이용 분석은 기본 꺼짐입니다.
      </p>
      <input
        type="hidden"
        name="legal_acceptances"
        value={JSON.stringify(signupAcceptances(documents))}
      />
    </fieldset>
  );
}
