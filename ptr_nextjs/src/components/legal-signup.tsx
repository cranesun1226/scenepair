"use client";
import { signupAcceptances, type SignupDocument } from "@/lib/legal";
export function LegalSignup({
  documents = ["age", "terms"],
}: {
  documents?: readonly SignupDocument[];
}) {
  return (
    <fieldset className="enrollment-fieldset legal-signup">
      <legend>가입 확인</legend>
      {documents.includes("age") ? (
        <label>
          <input type="checkbox" className="check" required name="age_confirmed" />
          <span>만 14세 이상입니다.</span>
        </label>
      ) : null}
      {documents.includes("terms") ? (
        <label>
          <input type="checkbox" className="check" required name="terms_accepted" />
          <span>
            <a href="/terms" target="_blank" rel="noreferrer">
              이용약관
            </a>
            을 읽고 수락합니다.
          </span>
        </label>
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
