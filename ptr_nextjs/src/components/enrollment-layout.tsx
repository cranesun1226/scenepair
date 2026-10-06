import { useId, type ReactNode } from "react";
import { BusinessIdentity } from "./business-identity";

const BUSINESS_STEPS = ["가입 신청", "이메일 확인", "전화 심사"];
const CREATOR_STEPS = ["계정 로그인", "채널 연결", "조건 등록"];

export function EnrollmentLayout({
  role,
  step,
  children,
  compact = false,
  accountCreated = false,
}: {
  role: "business" | "creator";
  step: number;
  children: ReactNode;
  compact?: boolean;
  accountCreated?: boolean;
}) {
  const id = useId();
  const business = role === "business";
  const steps = business
    ? accountCreated
      ? ["계정 가입", "광고주 정보", "전화 심사"]
      : BUSINESS_STEPS
    : CREATOR_STEPS;
  return (
    <section
      className={`enrollment ${compact ? "enrollment--compact" : ""} role-entry--${business ? "business" : "creator"}`}
      aria-labelledby={id}
    >
      {!compact ? (
        <div className="enrollment-intro">
          <p className="enrollment-eyebrow">
            {business ? "광고주와 인플루언서의 연결" : "인플루언서를 위한 포투런"}
          </p>
          <h2 id={id}>
            {business ? (
              <>
                함께할 인플루언서를
                <br />
                만나는 첫 단계.
              </>
            ) : (
              <>
                내 채널에 맞는
                <br />
                협업의 시작.
              </>
            )}
          </h2>
          <p className="enrollment-description">
            {business ? (
              <>
                {accountCreated
                  ? "계정 가입 후 광고주 정보를 등록하세요."
                  : "계정과 광고주 정보를 등록하세요."}
                <br />
                운영진이 담당자 번호로 직접 연락드립니다.
              </>
            ) : (
              <>
                채널을 연결하고 협업 조건을 등록하세요.
                <br />
                광고 제안부터 진행 관리까지 함께합니다.
              </>
            )}
          </p>
          <ol className="enrollment-steps" aria-label="이용 시작 순서">
            {steps.map((label, index) => (
              <li
                key={label}
                aria-current={step === index ? "step" : undefined}
                className={index < step ? "complete" : ""}
              >
                <span aria-hidden="true">{index < step ? "✓" : index + 1}</span>
                <div>
                  {label}
                  <small>
                    {
                      (business
                        ? [
                            "계정 인증과 가입 확인",
                            accountCreated
                              ? "기업과 담당자 정보 등록"
                              : "메일의 링크로 계정 소유 확인",
                            "운영진의 전화 확인 후 이용 시작",
                          ]
                        : [
                            "계정 인증 후 시작",
                            "본인의 채널 확인",
                            "제공하는 광고 유형과 가격 설정",
                          ])[index]
                    }
                  </small>
                </div>
              </li>
            ))}
          </ol>
          {business ? (
            <p className="enrollment-footnote">인플루언서 탐색부터 조건 협의까지.</p>
          ) : null}
        </div>
      ) : (
        <span id={id} className="visually-hidden">
          {business ? "광고주 계정" : "인플루언서 계정"}
        </span>
      )}
      <div className="enrollment-panel">{children}</div>
      <BusinessIdentity />
    </section>
  );
}

export function EnrollmentLegal() {
  return (
    <p className="enrollment-legal">
      <a href="/privacy" target="_blank" rel="noreferrer">
        개인정보 처리 안내
      </a>
      <span aria-hidden="true"> · </span>
      <a href="/terms" target="_blank" rel="noreferrer">
        이용 안내
      </a>
    </p>
  );
}
