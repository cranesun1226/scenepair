"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";
import { AuthMe, getMe } from "@/lib/auth";

type StateCopy = {
  title: string;
  description: string;
  notice?: string;
  showRejoinPolicy?: boolean;
  showWithdraw?: boolean;
};

const withdrawalCopy: Record<string, StateCopy> = {
  USER_REQUESTED: {
    title: "포투런 탈퇴를\n처리하고 있어요.",
    description: "계정 이용과 소유 제품 공개는 이미 중지됐어요.",
    showRejoinPolicy: true,
  },
  KAKAO_ACCOUNT_DELETED: {
    title: "카카오 계정 탈퇴를\n확인했어요.",
    description: "카카오 계정이 종료되어 포투런 계정도 탈퇴 처리하고 있어요.",
    showRejoinPolicy: true,
  },
  KAKAO_ACCOUNT_FORCED_DELETED: {
    title: "카카오 계정 종료를\n확인했어요.",
    description: "카카오에서 연결이 종료되어 포투런 계정도 탈퇴 처리하고 있어요.",
    showRejoinPolicy: true,
  },
  SIGNUP_CANCELLED: {
    title: "가입 취소를\n처리하고 있어요.",
    description: "임시 계정과 카카오 연결 정보를 정리하고 있어요.",
    showRejoinPolicy: true,
  },
  KAKAO_INCOMPLETE_SIGNUP: {
    title: "미완료 가입 정보를\n정리하고 있어요.",
    description: "가입이 완료되지 않아 임시 계정 정보를 정리하고 있어요.",
    showRejoinPolicy: true,
  },
  SIGNUP_EXPIRED: {
    title: "미완료 가입 정보를\n정리하고 있어요.",
    description: "가입 유효기간이 지나 임시 계정 정보를 정리하고 있어요.",
    showRejoinPolicy: true,
  },
  RECONNECT_EXPIRED: {
    title: "계정 정보를\n정리하고 있어요.",
    description: "카카오 재연결 대기 기간이 지나 탈퇴 처리를 시작했어요.",
    showRejoinPolicy: true,
  },
};

function formatDeadline(value?: string | null) {
  if (!value) return null;
  return new Intl.DateTimeFormat("ko-KR", {
    dateStyle: "long",
    timeStyle: "short",
    timeZone: "Asia/Seoul",
  }).format(new Date(value));
}

function copyFor(me: AuthMe | null, reason: string | null): StateCopy {
  if (!me?.authenticated && reason === "deletion_in_progress") {
    return {
      title: "이전 계정 정보를\n정리하고 있어요.",
      description: "삭제가 끝난 뒤 같은 카카오 계정으로 새로 가입할 수 있어요.",
      notice: "개인정보 정리 후 안전 확인에 최대 24시간이 더 걸릴 수 있어요. 잠시 후 다시 시도해주세요.",
      showRejoinPolicy: true,
    };
  }
  if (me?.status === "WITHDRAWAL_PENDING") {
    return withdrawalCopy[me.account_state?.withdrawal_reason ?? ""] ?? {
      title: "탈퇴를\n처리하고 있어요.",
      description: "계정 이용은 종료됐고 관련 정보를 안전하게 정리하고 있어요.",
      showRejoinPolicy: true,
    };
  }
  if (me?.status === "SUSPENDED") {
    return {
      title: "계정 이용이\n제한되어 있어요.",
      description: "이 계정은 운영 정책에 따라 현재 제품 등록과 광고 기능을 이용할 수 없어요.",
      notice: "이용 제한은 탈퇴와 다르며 계정 정보가 자동으로 삭제되지는 않아요.",
      showWithdraw: true,
    };
  }
  if (me?.status === "DELETED") {
    return {
      title: "계정 정리가\n완료됐어요.",
      description: "이전 계정은 복구되지 않으며 카카오로 다시 시작하면 새 계정이 만들어져요.",
      showRejoinPolicy: true,
    };
  }
  return {
    title: "계정 상태를\n확인할 수 없어요.",
    description: "카카오로 다시 로그인하면 현재 이용 가능한 절차를 안내해드려요.",
  };
}

export function RestrictedPanel() {
  const search = useSearchParams();
  const [me, setMe] = useState<AuthMe | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    void getMe().then(setMe).catch(() => setMe(null)).finally(() => setLoading(false));
  }, []);

  if (loading) {
    return <section className="auth-panel"><p className="loading-message" role="status">계정 상태를 확인하는 중…</p></section>;
  }

  const content = copyFor(me, search.get("reason"));
  const deadline = formatDeadline(me?.account_state?.withdrawal_cleanup_due_at);
  const [firstLine, secondLine] = content.title.split("\n");

  return <section className="auth-panel account-state-panel" aria-labelledby="account-state-title">
    <h1 id="account-state-title">{firstLine}<br />{secondLine}</h1>
    <p>{content.description}</p>
    {deadline && <div className="notice account-state-notice" role="status"><strong>개인정보 정리 예정</strong><span>{deadline}까지</span></div>}
    {content.notice && <div className="notice account-state-notice"><span>{content.notice}</span></div>}
    {content.showRejoinPolicy && <div className="account-state-policy"><strong>다시 가입하려면</strong><p>데이터 정리와 안전 확인이 끝난 뒤 카카오로 다시 시작해주세요. 새 계정으로 가입되며 이전 제품과 이용 기록은 복구되지 않아요.</p></div>}
    {content.showWithdraw && <Link className="button secondary account-submit reconnect-button" href="/account/withdraw">계정 탈퇴 알아보기</Link>}
    {!me?.authenticated && <Link className="button account-submit reconnect-button" href="/login">{search.get("reason") === "deletion_in_progress" ? "카카오로 다시 시도" : "카카오로 상태 확인하기"}</Link>}
    <Link className="text-link" href="/">홈으로 이동</Link>
  </section>;
}
