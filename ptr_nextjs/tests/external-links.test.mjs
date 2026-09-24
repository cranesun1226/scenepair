import assert from "node:assert/strict";
import test from "node:test";
import { safeExternalUrl, youtubeChannelUrl } from "../src/lib/external-links.ts";

test("등록 사이트의 HTTP(S) 주소만 외부 링크로 사용한다", () => {
  assert.equal(safeExternalUrl("https://company.example/path"), "https://company.example/path");
  assert.equal(safeExternalUrl("http://company.example"), "http://company.example/");
  assert.equal(safeExternalUrl("javascript:alert(1)"), null);
  assert.equal(safeExternalUrl("data:text/html,hello"), null);
  assert.equal(safeExternalUrl("https://user:secret@company.example"), null);
  assert.equal(safeExternalUrl("/relative"), null);
});

test("YouTube 채널 ID는 경로 구성요소로 인코딩한다", () => {
  assert.equal(youtubeChannelUrl("UC/a?b"), "https://www.youtube.com/channel/UC%2Fa%3Fb");
  assert.equal(youtubeChannelUrl(""), null);
});
