import assert from "node:assert/strict";
import { createServer } from "node:http";
import test from "node:test";
import { fetchUpstreamSession } from "../src/lib/upstream-session.ts";

async function serve(t, handler) {
  const server = createServer(handler);
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  t.after(() => {
    server.closeAllConnections();
    server.close();
  });
  return new URL(`http://127.0.0.1:${server.address().port}/api/auth/me/`);
}

test("접속 주소와 다른 역할 Host·세션 쿠키를 실제 HTTP 요청에 보존한다", async (t) => {
  const url = await serve(t, (req, res) => {
    assert.equal(req.url, "/api/auth/me/");
    assert.equal(req.headers.cookie, "role_session=test-session");
    assert.equal(req.headers.accept, "application/json");
    const valid = ["localhost:3100", "localhost:3200"].includes(req.headers.host);
    res.writeHead(valid ? 200 : 404, {
      "Set-Cookie": [
        "role_csrf=token; Path=/; SameSite=Lax",
        "role_session=renewed; HttpOnly; Path=/",
      ],
    });
    res.end(JSON.stringify(valid ? { user: { name: "QA" } } : { error: "WRONG_SURFACE" }));
  });
  for (const host of ["localhost:3100", "localhost:3200"]) {
    const result = await fetchUpstreamSession(url, host, "role_session=test-session");
    assert.deepEqual(result?.session, { user: { name: "QA" } });
    assert.equal(result?.setCookies.length, 2);
    assert.match(result.setCookies[1], /HttpOnly/);
  }
});

test("잘못된 응답과 실패 상태는 클라이언트 폴백으로 돌린다", async (t) => {
  for (const status of [200, 404, 503]) {
    const url = await serve(t, (_req, res) => {
      res.writeHead(status);
      res.end("not json");
    });
    assert.equal(await fetchUpstreamSession(url, "localhost:3100", ""), null);
  }
});

test("HTTPS 공개 진입점은 내부 HTTP 조회에도 HTTPS 종료 정보를 전달한다", async (t) => {
  const url = await serve(t, (req, res) => {
    if (req.headers["x-forwarded-proto"] !== "https") {
      res.writeHead(301, { Location: "https://porturun.com/api/auth/me/" });
      res.end();
      return;
    }
    res.end(JSON.stringify({ user: { name: "QA" } }));
  });
  assert.equal(await fetchUpstreamSession(url, "porturun.com", ""), null);
  assert.deepEqual((await fetchUpstreamSession(url, "porturun.com", "", 2500, "https"))?.session, {
    user: { name: "QA" },
  });
});

test("헤더나 본문이 멈춘 세션 조회도 제한 시간 안에 종료한다", async (t) => {
  for (const sendHeaders of [false, true]) {
    const url = await serve(t, (_req, res) => {
      if (sendHeaders) {
        res.writeHead(200);
        res.write('{"user":');
      }
    });
    assert.equal(await fetchUpstreamSession(url, "localhost:3100", "", 40), null);
  }
});
