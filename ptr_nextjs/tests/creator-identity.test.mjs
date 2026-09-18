import assert from "node:assert/strict";
import test from "node:test";
import { channelTitle, identityChannel } from "../src/lib/creator-api.ts";

function channel(id, status, title) {
  return { id, youtube_id: id, status, metadata_at: null, last_synced_at: null, metadata: { title } };
}

test("대표 채널은 연결된 채널을 우선한다", () => {
  const channels = [channel("a", "REAUTH_REQUIRED", "구채널"), channel("b", "CONNECTED", "새채널")];
  assert.equal(identityChannel(channels)?.id, "b");
  assert.equal(channelTitle(identityChannel(channels)), "새채널");
});

test("연결된 채널이 없으면 첫 채널로 폴백한다", () => {
  const channels = [channel("a", "PAUSED", "휴지채널")];
  assert.equal(identityChannel(channels)?.id, "a");
  assert.equal(identityChannel([]), undefined);
});
