import { request as httpRequest } from "node:http";
import { request as httpsRequest } from "node:https";

/** 역할 Host·쿠키와 공개 주소의 TLS 종료 정보를 내부 HTTP 조회에도 보존한다. */
export function fetchUpstreamSession(
  url: URL,
  host: string,
  cookie: string,
  timeoutMs = 2500,
  publicProtocol: "http" | "https" = url.protocol === "https:" ? "https" : "http",
): Promise<{ session: unknown; setCookies: string[] } | null> {
  return new Promise((resolve) => {
    const request = url.protocol === "https:" ? httpsRequest : httpRequest;
    const req = request(url, {
      headers: { host, cookie, accept: "application/json", "x-forwarded-proto": publicProtocol },
    });
    // 헤더뿐 아니라 응답 본문 수신까지 제한한다.
    const timeout = setTimeout(
      () => req.destroy(new Error("Session request timed out")),
      timeoutMs,
    );
    const finish = (result: { session: unknown; setCookies: string[] } | null) => {
      clearTimeout(timeout);
      resolve(result);
    };
    req.on("error", () => finish(null));
    req.on("response", (response) => {
      if (!response.statusCode || response.statusCode < 200 || response.statusCode >= 300) {
        response.resume();
        finish(null);
        return;
      }
      const chunks: Buffer[] = [];
      response.on("data", (chunk) => chunks.push(Buffer.from(chunk)));
      response.on("error", () => finish(null));
      response.on("end", () => {
        try {
          finish({
            session: JSON.parse(Buffer.concat(chunks).toString("utf8")),
            setCookies: response.headers["set-cookie"] || [],
          });
        } catch {
          finish(null);
        }
      });
    });
    req.end();
  });
}
