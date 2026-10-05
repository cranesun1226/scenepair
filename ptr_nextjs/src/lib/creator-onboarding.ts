import type { Channel, CreatorSession } from "./creator-api";

/** 조건 온보딩 화면 표시 여부. 완료 전에는 콘솔 대신 가입 흐름을 표시한다. */
export function needsMatchingOnboarding(
  session: CreatorSession | undefined,
  options: { ready: boolean; connecting: boolean },
): boolean {
  if (!session?.user || !options.ready || options.connecting) return false;
  // creator-api needsCreatorVerification과 같은 조건. 미인증이면 인증 게이트가 우선이다.
  if (!session.verified) return false;
  // 노출 중단은 게이트 대상이 아니다. 조건을 한 번이라도 등록했으면 콘솔을 연다.
  return !session.matching_onboarded && !session.matching_setup;
}

/** 온보딩 대상 채널. 선택 중이던 연결 채널은 유지하고 아니면 첫 연결 채널이다. */
export function onboardingChannelId(channels: readonly Channel[], selected: string): string {
  const connected = channels.filter((channel) => channel.status === "CONNECTED");
  if (connected.some((channel) => channel.id === selected)) return selected;
  return connected[0]?.id || "";
}

/** 저장된 조건이 현재 선택한 채널에서 읽힌 경우에만 온보딩 저장을 허용한다. */
export function onboardingProfileReady(channelId: string, loadedChannelId: string): boolean {
  return Boolean(channelId && channelId === loadedChannelId);
}
