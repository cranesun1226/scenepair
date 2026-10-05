import assert from "node:assert/strict";
import test from "node:test";
import { PINNED_THREADS_KEY, parsePinnedThreads, readPinnedThreads } from "../src/lib/chat-pins.ts";

const ID_A = "offer:11111111-1111-1111-1111-111111111111";
const ID_B = "offer:22222222-2222-2222-2222-222222222222";

function memoryStorage(initial = {}) {
  const store = new Map(Object.entries(initial));
  return {
    getItem: (key) => (store.has(key) ? store.get(key) : null),
    setItem: (key, value) => {
      store.set(key, String(value));
    },
  };
}

test("저장 키는 고정 네임스페이스를 쓴다", () => {
  assert.equal(PINNED_THREADS_KEY, "porturun:pinned-threads");
});

test("스레드 id 목록만 살리고 불량값은 버린다", () => {
  assert.deepEqual(parsePinnedThreads([ID_A, ID_B]), [ID_A, ID_B]);
  assert.deepEqual(
    parsePinnedThreads([ID_A, "offer:짧음", "campaign:1", 42, null, undefined, {}]),
    [ID_A],
  );
  assert.deepEqual(parsePinnedThreads("offer:1"), []);
  assert.deepEqual(parsePinnedThreads(null), []);
  assert.deepEqual(parsePinnedThreads({}), []);
});

test("읽기는 JSON·형식·예외를 견딘다", () => {
  assert.deepEqual(
    readPinnedThreads(memoryStorage({ [PINNED_THREADS_KEY]: JSON.stringify([ID_A, "junk"]) })),
    [ID_A],
  );
  assert.deepEqual(readPinnedThreads(memoryStorage()), []);
  assert.deepEqual(readPinnedThreads(memoryStorage({ [PINNED_THREADS_KEY]: "깨진 json{" })), []);
  assert.deepEqual(
    readPinnedThreads({
      getItem: () => {
        throw new Error("blocked");
      },
    }),
    [],
  );
});
