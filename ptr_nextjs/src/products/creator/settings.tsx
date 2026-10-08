"use client";
import Link from "next/link";
import { SectionHeader } from "@/components/ui";
import {
  AccountActions,
  EmailNotifications,
  type AccountSettingsProps,
} from "@/components/account-controls";
export function CreatorSettings(props: AccountSettingsProps) {
  return (
    <div className="settings-groups">
      <SectionHeader title="인플루언서 설정" />
      <section className="settings-group">
        <h3>내 계정</h3>
        <div>
          <strong>{props.userName}</strong>
          <p className="small-muted">
            카카오 계정으로 로그인 중입니다. YouTube 연결은 채널 관리에서 변경할 수 있습니다.
          </p>
        </div>
      </section>
      <section className="settings-group">
        <h3>채널·협업 조건</h3>
        <div className="form-actions">
          <Link className="button quiet" href="/console/channels?channelTab=manage">
            YouTube 연결 관리
          </Link>
          <Link className="button quiet" href="/console/channels?channelTab=profile">
            PPL 단가·협업 조건
          </Link>
        </div>
      </section>
      <EmailNotifications {...props} />
      <AccountActions {...props} />
    </div>
  );
}
