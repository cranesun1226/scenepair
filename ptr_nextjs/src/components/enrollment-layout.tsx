import Link from "next/link";
import { useId, type ReactNode } from "react";
import { Brand } from "./brand";
import { BusinessIdentity } from "./business-identity";

const STEPS = {
  creator: ["카카오 가입", "채널 연결", "단가 등록"],
  business: ["가입 신청", "이메일 확인", "전화 확인"],
  businessAccount: ["이메일 가입", "광고주 정보", "전화 확인"],
};
const DEFAULT_COPY = {
  creator: {
    headline: ["PPL 영업,", "포투런에 맡기세요"] as const,
    lead: "채널을 연결하고 단가만 정하면 바로 시작이에요.",
  },
  business: {
    headline: ["PPL 할 유튜버,", "단가 보고 고르세요"] as const,
    lead: "광고주 확인을 마치면 인플루언서를 단가와 함께 볼 수 있어요.",
  },
};

/**
 * 가입 후 콘솔에 들어가기 전 화면의 공통 틀. 홈과 같은 어두운 면에 짧은 제목과 진행 단계를,
 * 밝은 면에 입력 하나를 둔다. 작은 화면에서는 어두운 면이 위쪽 머리말이 된다.
 */
export function EnrollmentLayout({
  role,
  step,
  children,
  compact = false,
  accountCreated = false,
  headline,
  lead,
  aside,
}: {
  role: "business" | "creator";
  step: number;
  children: ReactNode;
  /** 진행 단계 없이 제목만 두는 단독 화면(비밀번호 재설정 등). */
  compact?: boolean;
  accountCreated?: boolean;
  headline?: readonly [string, string];
  lead?: string;
  /** 어두운 면 아래쪽에 두는 보조 내용(넓은 화면에서만 보인다). */
  aside?: ReactNode;
}) {
  const id = useId();
  const business = role === "business";
  const steps = business
    ? accountCreated
      ? STEPS.businessAccount
      : STEPS.business
    : STEPS.creator;
  const copy = DEFAULT_COPY[role];
  const [first, second] = headline || copy.headline;
  return (
    <section
      className={`enrollment enrollment--split${compact ? " enrollment--compact" : ""} role-entry--${role}`}
      aria-labelledby={id}
    >
      <div className="enrollment-intro">
        <Link href="/" className="enrollment-brand" aria-label="포투런 홈">
          <Brand variant="combined" tone="reverse" decorative priority />
        </Link>
        <p className="enrollment-badge">{business ? "광고주" : "인플루언서"}</p>
        <p className="enrollment-headline" id={id}>
          {first}
          <br />
          <em>{second}</em>
        </p>
        <p className="enrollment-lead">{lead ?? copy.lead}</p>
        {!compact ? (
          <ol className="enrollment-steps" aria-label="이용 시작 순서">
            {steps.map((label, index) => (
              <li
                key={label}
                aria-current={step === index ? "step" : undefined}
                className={index < step ? "complete" : undefined}
              >
                <span aria-hidden="true">{index < step ? "✓" : index + 1}</span>
                {label}
                {index < step ? <span className="visually-hidden"> 완료</span> : null}
              </li>
            ))}
          </ol>
        ) : null}
        {aside ? <div className="enrollment-aside">{aside}</div> : null}
      </div>
      <div className="enrollment-main">
        <div className="enrollment-panel">{children}</div>
      </div>
      <div className="enrollment-foot">
        <BusinessIdentity />
      </div>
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
