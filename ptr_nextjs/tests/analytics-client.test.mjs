import assert from "node:assert/strict";
import { registerHooks } from "node:module";
import test from "node:test";

test("미동의·철회 수집을 차단하고 동의 후 SDK 재시도와 이벤트 순서를 보존한다", async () => {
  const previousKey = process.env.NEXT_PUBLIC_POSTHOG_KEY;
  const previousWindow = globalThis.window;
  const previousFrame = globalThis.requestAnimationFrame;
  const frames = [],
    idle = [],
    calls = [];
  let attempts = 0,
    firstReady,
    secondReady;
  const first = new Promise((resolve) => {
    firstReady = resolve;
  });
  const second = new Promise((resolve) => {
    secondReady = resolve;
  });
  const client = {
    opt_in_capturing: () => calls.push("opt_in"),
    opt_out_capturing: () => calls.push("opt_out"),
    identify: () => calls.push("identify"),
    reset: () => calls.push("reset"),
    capture: (name) => calls.push(name),
  };
  globalThis.__porturunAnalyticsFixture = {
    init(_key, options) {
      attempts++;
      if (attempts === 1) {
        firstReady();
        throw new Error("isolated SDK startup failure");
      }
      options.loaded(client);
      secondReady();
    },
  };
  const hook = registerHooks({
    resolve(specifier, context, next) {
      if (context.parentURL?.endsWith("/src/lib/analytics-client.ts")) {
        if (["./posthog", "./analytics-queue"].includes(specifier))
          return next(specifier + ".ts", context);
        if (specifier === "posthog-js")
          return {
            url: "data:text/javascript,export default globalThis.__porturunAnalyticsFixture",
            shortCircuit: true,
          };
      }
      return next(specifier, context);
    },
  });
  try {
    process.env.NEXT_PUBLIC_POSTHOG_KEY = "phc_isolated_unit";
    globalThis.window = {
      location: { hostname: "localhost", protocol: "http:" },
      requestIdleCallback: (callback) => idle.push(callback),
    };
    globalThis.requestAnimationFrame = (callback) => frames.push(callback);
    const analytics = await import("../src/lib/analytics-client.ts");
    analytics.withAnalytics((loaded) => loaded.identify());
    analytics.capture("without-consent", {});
    analytics.startAnalytics();
    assert.equal(frames.length, 0);
    assert.equal(attempts, 0);
    assert.deepEqual(calls, []);
    analytics.setAnalyticsConsent(true);
    analytics.capture("withdrawn-during-import", {});
    frames.shift()(0);
    frames.shift()(0);
    idle.shift()();
    analytics.setAnalyticsConsent(false);
    await new Promise((resolve) => setImmediate(resolve));
    assert.equal(attempts, 0);
    assert.deepEqual(calls, []);
    analytics.setAnalyticsConsent(true);
    analytics.withAnalytics((loaded) => loaded.identify());
    analytics.capture("console_panel_painted", { panel: "workspace" });
    analytics.withAnalytics((loaded) => loaded.reset());
    analytics.capture("web_vital", { metric: "LCP", value: 100 });
    assert.equal(frames.length, 1);
    assert.equal(attempts, 0);
    assert.deepEqual(calls, []);
    frames.shift()(0);
    assert.equal(attempts, 0);
    frames.shift()(0);
    assert.equal(attempts, 0);
    assert.equal(idle.length, 1);
    idle.shift()();
    await first;
    await new Promise((resolve) => setImmediate(resolve));
    assert.deepEqual(calls, []);
    analytics.capture("console_panel_ready", { panel: "workspace" });
    frames.shift()(0);
    frames.shift()(0);
    idle.shift()();
    await second;
    assert.equal(attempts, 2);
    assert.deepEqual(calls, [
      "opt_in",
      "identify",
      "console_panel_painted",
      "reset",
      "web_vital",
      "console_panel_ready",
    ]);
    delete process.env.NEXT_PUBLIC_POSTHOG_KEY;
    analytics.withAnalytics((loaded) => loaded.identify());
    analytics.capture("web_vital", { metric: "LCP", value: 100 });
    assert.equal(calls.length, 6);
    analytics.setAnalyticsConsent(false);
    analytics.capture("after-withdrawal", {});
    analytics.withAnalytics((loaded) => loaded.identify());
    assert.deepEqual(calls.slice(-2), ["opt_out", "reset"]);
    assert.equal(calls.length, 8);
    assert.equal(frames.length, 0);
  } finally {
    hook.deregister();
    if (previousKey === undefined) delete process.env.NEXT_PUBLIC_POSTHOG_KEY;
    else process.env.NEXT_PUBLIC_POSTHOG_KEY = previousKey;
    globalThis.window = previousWindow;
    globalThis.requestAnimationFrame = previousFrame;
    delete globalThis.__porturunAnalyticsFixture;
  }
});
