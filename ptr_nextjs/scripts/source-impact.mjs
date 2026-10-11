import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import ts from "typescript";

const require = createRequire(import.meta.resolve("next/package.json"));
const postcss = require("postcss");

const directives = (source) =>
  [...source.matchAll(/\/\/[^\r\n]*|\/\*[\s\S]*?\*\/|^#![^\r\n]*/gm)]
    .filter(([comment]) =>
      /@[a-zA-Z][\w-]*(?![\w/-])|eslint|prettier|stylelint|istanbul|\bc8\b|source(?:Mapping)?URL|webpack|vite|__[A-Z_]+__|autoprefixer|postcss|^#!/i.test(
        comment,
      ),
    )
    .map((match) => [match.index, match[0]]);

function syntax(path, source) {
  if (path.endsWith(".css")) {
    const tree = postcss.parse(source);
    const visit = (node) => {
      if (node.type === "comment") return undefined;
      const fields = Object.fromEntries(
        Object.entries(node).filter(
          ([key]) => !["raws", "source", "parent", "nodes"].includes(key),
        ),
      );
      const { nodes } = node;
      return { ...fields, ...(nodes ? { nodes: nodes.map(visit).filter(Boolean) } : {}) };
    };
    return visit(tree);
  }
  const tree = ts.createSourceFile(path, source, ts.ScriptTarget.Latest, true);
  if (tree.parseDiagnostics.length) throw new Error("Invalid source");
  return ts
    .createPrinter({ removeComments: true, newLine: ts.NewLineKind.LineFeed })
    .printFile(tree);
}

const unchanged = [];
for (const { path, before, after } of JSON.parse(readFileSync(0, "utf8"))) {
  try {
    if (
      JSON.stringify(directives(before)) === JSON.stringify(directives(after)) &&
      JSON.stringify(syntax(path, before)) === JSON.stringify(syntax(path, after))
    ) {
      unchanged.push(path);
    }
  } catch {
    // Invalid or unsupported syntax must retain its validation scope.
  }
}
process.stdout.write(JSON.stringify(unchanged));
