import assert from "node:assert/strict";
import test from "node:test";
import { unifiedAuthEnabled } from "../src/lib/auth-config.ts";

test("shared authentication flag accepts Django boolean values", () => {
  for (const value of [
    "true",
    "True",
    "TRUE",
    "1",
    "2",
    "-1",
    "0_1",
    " true ",
    "yes",
    "on",
    "ok",
    "y",
  ]) {
    assert.equal(unifiedAuthEnabled(value), true, value);
  }
  for (const value of ["false", "False", "0", "-0", "no", "off", "", "unknown"]) {
    assert.equal(unifiedAuthEnabled(value), false, value);
  }
});
