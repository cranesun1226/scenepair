import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";

const require = createRequire(import.meta.url);
const configRequire = createRequire(require.resolve("eslint-config-next"));
const lintRequire = createRequire(configRequire.resolve("@next/eslint-plugin-next"));
const globRequire = createRequire(lintRequire.resolve("fast-glob"));
const matcherRequire = createRequire(globRequire.resolve("micromatch"));
const braces = matcherRequire("braces");
const nextRequire = createRequire(require.resolve("next/package.json"));
const postcssRequire = createRequire(nextRequire.resolve("postcss"));
const sourceMap = postcssRequire("source-map-js");

for (const [left, right] of [
  ["{", "}"],
  ["(", ")"],
]) {
  for (const method of ["parse", "compile", "expand", "stringify"]) {
    test(`braces ${method} rejects excessive ${left} nesting before recursive walking`, () => {
      const pattern = left.repeat(4000) + "a,b" + right.repeat(4000);
      assert.throws(() => braces[method](pattern), {
        name: "SyntaxError",
        message: "Pattern nesting exceeds max depth (100)",
      });
    });
  }
}

test("braces preserves supported patterns and the nesting boundary", () => {
  assert.deepEqual(braces.expand("src/{pages,app}/*.{js,tsx}"), [
    "src/pages/*.js",
    "src/pages/*.tsx",
    "src/app/*.js",
    "src/app/*.tsx",
  ]);
  assert.doesNotThrow(() => braces.compile("{".repeat(100) + "a,b" + "}".repeat(100)));
  assert.throws(() => braces.compile("{".repeat(101) + "a,b" + "}".repeat(101)), SyntaxError);
  assert.doesNotThrow(() => braces.compile("\\{".repeat(1000)));
});

test("source-map-js handles huge indexed offsets without walking billions of lines", () => {
  const map = {
    version: 3,
    sections: [
      {
        offset: { line: 1_000_000_000, column: 0 },
        map: {
          version: 3,
          sources: ["synthetic.js"],
          sourcesContent: ["x"],
          names: [],
          mappings: "AAAA",
        },
      },
    ],
  };
  assert.throws(() => new sourceMap.SourceMapConsumer(map), /Section offset line must not exceed/);
  map.sections[0].offset.line = 1_000_000;
  const consumer = new sourceMap.SourceMapConsumer(map);
  const node = sourceMap.SourceNode.fromStringWithSourceMap("x", consumer);
  assert.equal(node.toString(), "x");
});

test("sharp uses patched librsvg and preserves SVG to PNG conversion", async () => {
  const sharp = require("sharp");
  const [major, minor, patch] = sharp.versions.rsvg.split(".").map(Number);
  assert.ok(major > 2 || (major === 2 && (minor > 63 || (minor === 63 && patch >= 2))));
  const image = await sharp(
    Buffer.from(
      '<svg xmlns="http://www.w3.org/2000/svg" width="1" height="1"><rect width="1" height="1" fill="red"/></svg>',
    ),
  )
    .png()
    .toBuffer();
  const metadata = await sharp(image).metadata();
  assert.equal(metadata.format, "png");
  assert.equal(metadata.width, 1);
  assert.equal(metadata.height, 1);
});
