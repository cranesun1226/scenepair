import { copyFileSync } from "node:fs";
import { spawnSync } from "node:child_process";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";
import { resolve } from "node:path";
const require = createRequire(import.meta.url);
const [command, product, ...args] = process.argv.slice(2);
if (
  !["build", "dev", "start", "typegen"].includes(command) ||
  !["compat", "creator", "advertiser"].includes(product)
)
  throw new Error("제품과 명령을 확인하세요.");
const root = fileURLToPath(new URL("../", import.meta.url));
const cwd = product === "compat" ? root : resolve(root, "apps", product);
if (product !== "compat")
  copyFileSync(resolve(root, "src/app/favicon.ico"), resolve(cwd, "app/favicon.ico"));
const options = ["dev", "start"].includes(command)
  ? [
      "--hostname",
      "0.0.0.0",
      ...(!args.includes("--port") && !args.includes("-p")
        ? ["--port", product === "advertiser" ? "3200" : "3000"]
        : []),
    ]
  : [];
const result = spawnSync(
  process.execPath,
  [require.resolve("next/dist/bin/next"), command, ...options, ...args],
  { cwd, stdio: "inherit", env: process.env },
);
if (result.error) throw result.error;
if (result.status) process.exit(result.status);
if (command === "build") {
  const checked = spawnSync(
    process.execPath,
    [resolve(root, "scripts/check-preload-manifest.mjs"), resolve(cwd, ".next")],
    { stdio: "inherit" },
  );
  process.exit(checked.status ?? 1);
}
