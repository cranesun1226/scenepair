import type { Channel } from "./creator-api";

export const CREATOR_PERIODS = [28, 90, 365] as const;

export function parseCreatorPeriod(value: string | null): number {
  const period = Number(value);
  return CREATOR_PERIODS.includes(period as (typeof CREATOR_PERIODS)[number]) ? period : 28;
}

/** URL의 채널 선택을 검증하고, 없거나 유효하지 않으면 첫 채널을 고른다. */
export function readCreatorChannel(search: URLSearchParams, channels: readonly Pick<Channel, "id">[]): string {
  const requested = search.get("channel") || "";
  return channels.some(channel => channel.id === requested) ? requested : channels[0]?.id || "";
}
