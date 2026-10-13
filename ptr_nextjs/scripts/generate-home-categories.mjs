// Run from any directory when changing the canonical PPL taxonomy.
import { readFileSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { format } from "prettier";

const taxonomy = JSON.parse(
  readFileSync(new URL("../../ptr_django/automation/ppl_taxonomy.json", import.meta.url), "utf8"),
);
const rows = taxonomy.categories.map(({ id, label, default: initial }) => ({
  id,
  label,
  default: initial,
}));
const output = new URL("../src/lib/home-categories.ts", import.meta.url);
writeFileSync(
  output,
  await format(
    "// Generated from automation/ppl_taxonomy.json by scripts/generate-home-categories.mjs.\n" +
      "// Counts are deliberately unknown until the topics response arrives.\n" +
      `export const HOME_CATEGORY_OPTIONS = ${JSON.stringify(rows)} as const;\n`,
    { filepath: fileURLToPath(output) },
  ),
);
