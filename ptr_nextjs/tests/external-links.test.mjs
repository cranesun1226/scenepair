import assert from "node:assert/strict";
import test from "node:test";
import {
  latestPplVideo,
  safeExternalUrl,
  youtubeChannelUrl,
  youtubeThumbnail,
  youtubeVideoId,
} from "../src/lib/external-links.ts";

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

const evidence = (updates = {}) => ({
  source: "YOUTUBE",
  source_label: "YouTube 영상",
  url: "https://www.youtube.com/watch?v=ABCDEFGHIJK",
  title: "제품 사용기",
  channel_name: "리뷰 채널",
  published_on: null,
  checked_on: "2026-09-28",
  ...updates,
});

test("최근 PPL은 확인일보다 게시일을 우선하고 원본 순서를 보존한다", () => {
  const older = evidence({ published_on: "2026-08-01" });
  const latest = evidence({ published_on: "2026-09-01", checked_on: "2026-09-02" });
  const undated = evidence();
  const rows = [older, undated, latest];
  assert.equal(latestPplVideo(rows), latest);
  assert.deepEqual(rows, [older, undated, latest]);
});

test("게시일이 없거나 같으면 확인일을 비교하고 완전히 같으면 응답 순서를 유지한다", () => {
  const older = evidence({ checked_on: "2026-09-01" });
  const recent = evidence();
  assert.equal(latestPplVideo([older, recent]), recent);
  const first = evidence({ published_on: "2026-09-01" });
  const same = evidence({ published_on: "2026-09-01" });
  assert.equal(latestPplVideo([first, same]), first);
  assert.equal(
    latestPplVideo([evidence({ published_on: "2026-09-01", checked_on: "2026-09-02" }), first]),
    first,
  );
});

test("PPL 링크는 YouTube 근거의 안전한 외부 주소만 선택한다", () => {
  const invalid = [
    evidence({ source: "TRANSPARENCY" }),
    evidence({ source: "OTHER" }),
    evidence({ url: "javascript:alert(1)" }),
    evidence({ url: "https://user:secret@example.com" }),
    evidence({ url: "/relative" }),
  ];
  assert.equal(latestPplVideo(invalid), null);
  const valid = evidence();
  assert.equal(latestPplVideo([...invalid, valid]), valid);
  assert.equal(latestPplVideo([]), null);
});

test("YouTube 영상 ID는 알려진 주소 형식에서만 꺼낸다", () => {
  assert.equal(youtubeVideoId("https://www.youtube.com/watch?v=ABCDEFGHIJK&t=45s"), "ABCDEFGHIJK");
  assert.equal(youtubeVideoId("https://youtu.be/ABCDEFGHIJK?t=1"), "ABCDEFGHIJK");
  assert.equal(youtubeVideoId("https://m.youtube.com/shorts/ABCDEFGHIJK"), "ABCDEFGHIJK");
  assert.equal(youtubeVideoId("https://www.youtube.com/watch?v=short"), null);
  assert.equal(youtubeVideoId("https://evil.example/watch?v=ABCDEFGHIJK"), null);
  assert.equal(youtubeVideoId("https://user:secret@youtu.be/ABCDEFGHIJK"), null);
  assert.equal(
    youtubeThumbnail("https://youtu.be/ABCDEFGHIJK"),
    "https://i.ytimg.com/vi/ABCDEFGHIJK/mqdefault.jpg",
  );
  assert.equal(youtubeThumbnail(""), null);
});

test("영상 주소 변형은 같은 썸네일 ID로 읽고 호스트 위조는 거른다", () => {
  for (const url of [
    "https://youtu.be/ABCDEFGHIJK?t=30",
    "https://youtube.com/watch?si=source&v=ABCDEFGHIJK",
    "https://music.youtube.com/live/ABCDEFGHIJK",
    "https://www.youtube.com/v/ABCDEFGHIJK",
  ])
    assert.equal(youtubeVideoId(url), "ABCDEFGHIJK");
  assert.equal(youtubeVideoId("https://youtube.com.attacker.test/watch?v=ABCDEFGHIJK"), null);
});
