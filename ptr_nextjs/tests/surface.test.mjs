import assert from "node:assert/strict";
import test from "node:test";
import { hostMatchesUrl, legacySurfaceRedirect, surfaceForHost } from "../src/lib/surface-host.ts";

const urls = {
  main: "http://localhost:3000",
  influencer: "http://localhost:3100",
  advertiser: "http://localhost:3200",
};

test("localhost와 loopback 주소를 같은 로컬 서비스로 판별한다", () => {
  assert.equal(surfaceForHost("localhost:3000", urls), "main");
  assert.equal(surfaceForHost("127.0.0.1:3100", urls), "influencer");
  assert.equal(surfaceForHost("127.0.0.1:3200", urls), "advertiser");
});

test("다른 포트 또는 알 수 없는 Host는 역할 서비스로 판별하지 않는다", () => {
  assert.equal(surfaceForHost("127.0.0.1:9999", urls), "unknown");
  assert.equal(surfaceForHost("example.test:3000", urls), "unknown");
  assert.equal(surfaceForHost(null, urls), "unknown");
});

const consolidated = { ...urls, influencer: urls.main };

test("메인은 인플루언서로 판별하고 광고주와 포트를 분리한다", () => {
  assert.equal(surfaceForHost("localhost:3000", consolidated), "influencer");
  assert.equal(surfaceForHost("127.0.0.1:3000", consolidated), "influencer");
  assert.equal(surfaceForHost("localhost:3200", consolidated), "advertiser");
  assert.equal(surfaceForHost("localhost:3100", consolidated), "unknown");
  assert.equal(hostMatchesUrl("localhost:3000", consolidated.main), true);
  assert.equal(hostMatchesUrl("localhost:3200", consolidated.main), false);
  const live = {
    main: "https://porturun.com",
    influencer: "https://porturun.com",
    advertiser: "https://advertiser.porturun.com",
  };
  assert.equal(surfaceForHost("porturun.com", live), "influencer");
  assert.equal(surfaceForHost("advertiser.porturun.com", live), "advertiser");
});

test("이전 화면 링크는 새 홈으로 이동하되 인증 쿼리와 외부 원점을 전달하지 않는다", () => {
  assert.equal(
    legacySurfaceRedirect(
      "localhost:3100",
      "/?tab=channel&channelTab=pricing",
      consolidated,
      urls.influencer,
    ),
    "http://localhost:3000/?tab=channel&channelTab=pricing",
  );
  assert.equal(
    legacySurfaceRedirect(
      "localhost:3100",
      "/connect?code=secret&state=secret",
      consolidated,
      urls.influencer,
    ),
    "http://localhost:3000/connect",
  );
  assert.equal(
    legacySurfaceRedirect(
      "localhost:3100",
      "/api/auth/kakao/callback/?code=secret",
      consolidated,
      urls.influencer,
    ),
    "http://localhost:3000/?notice=AUTH_RETRY",
  );
  assert.equal(
    legacySurfaceRedirect("localhost:3100", "//evil.test/connect", consolidated, urls.influencer),
    "http://localhost:3000/connect",
  );
  assert.equal(legacySurfaceRedirect("localhost:3000", "/", consolidated, urls.influencer), null);
  assert.equal(legacySurfaceRedirect("localhost:3200", "/", consolidated, urls.influencer), null);
  assert.equal(legacySurfaceRedirect("evil.test:3100", "/", consolidated, urls.influencer), null);
  assert.equal(legacySurfaceRedirect("localhost:3100", "/", urls, urls.influencer), null);
});
