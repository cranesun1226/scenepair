import assert from "node:assert/strict";
import test from "node:test";
import { surfaceForHost } from "../src/lib/surface-host.ts";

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
