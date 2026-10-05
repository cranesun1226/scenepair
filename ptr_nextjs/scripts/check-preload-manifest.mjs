import { existsSync, readFileSync, readdirSync } from "node:fs";
import { join, resolve } from "node:path";

const output = resolve(process.argv[2] || ".next");
const references = new Set();
function inspect(directory) {
  for (const entry of readdirSync(directory, { withFileTypes: true })) {
    const file = join(directory, entry.name);
    if (entry.isDirectory()) inspect(file);
    else if (entry.name === "react-loadable-manifest.json") {
      const manifest = JSON.parse(readFileSync(file, "utf8"));
      for (const preloadModule of Object.values(manifest))
        for (const asset of preloadModule.files || []) references.add(asset);
    }
  }
}
inspect(join(output, "server"));
const missing = [...references].filter((asset) => !existsSync(join(output, asset)));
if (missing.length)
  throw new Error(`Dynamic preload manifest references missing assets:\n${missing.join("\n")}`);
console.log(`Dynamic preload integrity: ${references.size} existing assets.`);
