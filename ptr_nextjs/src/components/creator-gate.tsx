"use client";

import { GateAccountActions } from "./gate-account";
import { EnrollmentLayout } from "./enrollment-layout";
import { LandingIcon } from "./landing-parts";
import { OAuthForm } from "./youtube-connect";

export function CreatorVerificationGate({
  csrf,
  configured,
  reconnectOnly,
  busy,
  onLogout,
}: {
  csrf: string;
  configured: boolean;
  reconnectOnly: boolean;
  busy: boolean;
  onLogout: () => void;
}) {
  return (
    <EnrollmentLayout
      role="creator"
      step={1}
      headline={
        reconnectOnly ? ["채널 연결이", "끊겼어요"] : ["가입 완료!", "채널만 연결하면 돼요"]
      }
      lead={
        reconnectOnly
          ? "다시 연결하면 기존 협업을 그대로 이어가요."
          : "연결하고 단가만 정하면 바로 시작이에요."
      }
    >
      <span className="enrollment-status">{reconnectOnly ? "채널 재연결 필요" : "가입 완료"}</span>
      <h1>{reconnectOnly ? "채널을 다시 연결해 주세요" : "내 YouTube 채널을 연결하세요"}</h1>
      <p className="enrollment-description">
        {reconnectOnly
          ? "연결이 끊긴 채널을 다시 확인해요."
          : "본인 채널인지 확인하고 프로필을 만들어요."}
      </p>
      <ul className="enrollment-trust">
        <li>
          <span className="enrollment-trust-icon">
            <LandingIcon name="eye" />
          </span>
          <span>
            <strong>읽기 전용 연결</strong>
            <small>업로드·수정·삭제 권한은 요청하지 않아요</small>
          </span>
        </li>
        <li>
          <span className="enrollment-trust-icon">
            <LandingIcon name="lock" />
          </span>
          <span>
            <strong>통계는 동의한 범위만</strong>
            <small>성과·시청자 통계는 따로 동의해야 공개돼요</small>
          </span>
        </li>
      </ul>
      <OAuthForm
        csrf={csrf}
        configured={configured}
        label={reconnectOnly ? "YouTube 채널 다시 연결" : "YouTube 채널 연결"}
      />
      {!configured ? (
        <p className="setup-notice" role="status">
          채널 연결을 준비 중입니다. 잠시 후 다시 시도해 주세요.
        </p>
      ) : null}
      <GateAccountActions csrf={csrf} busy={busy} onLogout={onLogout} />
    </EnrollmentLayout>
  );
}
