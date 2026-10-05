import assert from "node:assert/strict";
import test from "node:test";
import { createResizeObserver } from "../src/components/resize-observer.ts";

function fixture(run) {
  const previous = {
    ResizeObserver: globalThis.ResizeObserver,
    requestAnimationFrame: globalThis.requestAnimationFrame,
    cancelAnimationFrame: globalThis.cancelAnimationFrame,
  };
  const frames = new Map();
  let source,
    id = 0;
  globalThis.ResizeObserver = class {
    constructor(callback) {
      this.callback = callback;
      this.targets = [];
      // eslint-disable-next-line @typescript-eslint/no-this-alias -- Capture the observer instance for callback tests.
      source = this;
    }
    observe(target) {
      this.targets.push(target);
    }
    disconnect() {
      this.targets = [];
    }
  };
  globalThis.requestAnimationFrame = (callback) => {
    frames.set(++id, callback);
    return id;
  };
  globalThis.cancelAnimationFrame = (key) => frames.delete(key);
  try {
    run({ frames, source: () => source });
  } finally {
    Object.assign(globalThis, previous);
  }
}

test("크기 알림에서는 레이아웃을 바로 변경하지 않고 다음 프레임에 모은다", () =>
  fixture(({ frames, source }) => {
    const calls = [];
    createResizeObserver((entries, observer) => calls.push([entries, observer]));
    source().callback([{ target: "first" }], source());
    source().callback([{ target: "latest" }], source());
    assert.equal(calls.length, 0);
    assert.equal(frames.size, 1);
    [...frames.values()][0]();
    assert.deepEqual(calls, [[[{ target: "latest" }], source()]]);
  }));

test("다음 크기 변경도 새 프레임에서 반영한다", () =>
  fixture(({ frames, source }) => {
    let calls = 0;
    createResizeObserver(() => calls++);
    source().callback([], source());
    [...frames.values()][0]();
    frames.clear();
    source().callback([], source());
    assert.equal(frames.size, 1);
    [...frames.values()][0]();
    assert.equal(calls, 2);
  }));

test("관찰을 해제하면 예약된 레이아웃 갱신도 취소한다", () =>
  fixture(({ frames, source }) => {
    const observer = createResizeObserver(() => assert.fail("해제 후 갱신"));
    observer.observe({});
    source().callback([], source());
    observer.disconnect();
    assert.equal(frames.size, 0);
    assert.deepEqual(source().targets, []);
  }));
