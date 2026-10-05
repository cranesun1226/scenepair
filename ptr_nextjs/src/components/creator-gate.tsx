"use client";

import { GateAccountActions } from "./gate-account";
import { EnrollmentLayout } from "./enrollment-layout";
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
    <EnrollmentLayout role="creator" step={1}>
      <span className="enrollment-status">
        {reconnectOnly ? "채널 재연결 필요" : "계정 로그인 완료"}
      </span>
      <h1>{reconnectOnly ? "채널을 다시 연결해 주세요" : "내 채널을 연결하세요"}</h1>
      <p className="enrollment-description">
        {reconnectOnly
          ? "채널 연결이 끊겼어요. 다시 연결하면 기존 협업을 이어갈 수 있습니다."
          : "본인이 관리하는 채널을 확인합니다. 연결 후 협업할 광고 유형과 가격을 등록하면 시작할 수 있어요."}
      </p>
      <div className="enrollment-receipt">
        <strong>채널 데이터는 읽기 전용으로 연결해요</strong>
        <p>
          영상 업로드·수정·삭제 권한은 요청하지 않습니다. 채널명·이미지와 등록한 협업 가격은 탐색에
          표시됩니다. 성과·시청자 통계는 별도 동의한 범위에서 인증된 광고주에게 제공됩니다.
        </p>
      </div>
      <OAuthForm
        csrf={csrf}
        configured={configured}
        label={reconnectOnly ? "채널 다시 연결" : "채널 연결"}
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
