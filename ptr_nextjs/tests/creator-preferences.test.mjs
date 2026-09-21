import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import { parseCreatorPeriod, readCreatorChannel } from "../src/lib/creator-preferences.ts";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");

test("채널 URL 선호를 검증하고 기본 채널로 복구한다", () => {
  const channels = [{ id: "a" }, { id: "b" }];
  assert.equal(readCreatorChannel(new URLSearchParams("channel=b"), channels), "b");
  assert.equal(readCreatorChannel(new URLSearchParams("channel=missing"), channels), "a");
  assert.equal(readCreatorChannel(new URLSearchParams(), channels), "a");
  assert.equal(readCreatorChannel(new URLSearchParams("channel=a"), []), "");
});

test("분석 기간 URL 선호를 검증하고 기본값으로 복구한다", () => {
  assert.equal(parseCreatorPeriod("90"), 90);
  assert.equal(parseCreatorPeriod("365"), 365);
  assert.equal(parseCreatorPeriod("28"), 28);
  assert.equal(parseCreatorPeriod("30"), 28);
  assert.equal(parseCreatorPeriod(null), 28);
});

test("브라우저 뒤로·앞으로 이동은 채널과 기간 선호를 다시 읽는다", () => {
  const source = readFileSync(join(root, "src/components/creator-app.tsx"), "utf8");
  assert.match(source, /function syncPreferencesFromUrl\(\)/);
  assert.match(source, /window\.addEventListener\("popstate", syncPreferencesFromUrl\)/);
  assert.match(source, /setPeriod\(parseCreatorPeriod\(search\.get\("period"\)\)\)/);
  assert.match(source, /setSelected\(readCreatorChannel\(search, channels\)\)/);
});
