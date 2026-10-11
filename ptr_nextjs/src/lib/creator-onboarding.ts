import type { Channel, CreatorSession } from "./creator-api";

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

export function onboardingChannelId(channels: readonly Channel[], selected: string): string {
  const connected = channels.filter((channel) => channel.status === "CONNECTED");
  if (connected.some((channel) => channel.id === selected)) return selected;
  return connected[0]?.id || "";
}

export function onboardingProfileReady(channelId: string, loadedChannelId: string): boolean {
  return Boolean(channelId && channelId === loadedChannelId);
}
