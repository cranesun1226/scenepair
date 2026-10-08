import { cpSync, mkdirSync, rmSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";
const product = process.argv[2] || "compat";
if (!["compat", "creator", "advertiser"].includes(product)) throw new Error("제품을 확인하세요.");
const app = product === "compat" ? "." : `apps/${product}`;
const destination = resolve("runtime");
rmSync(destination, { recursive: true, force: true });
cpSync(resolve(app, ".next/standalone"), destination, { recursive: true, verbatimSymlinks: true });
const assets = resolve(destination, app);
mkdirSync(resolve(assets, ".next"), { recursive: true });
cpSync(resolve(app, ".next/static"), resolve(assets, ".next/static"), { recursive: true });
cpSync(resolve("public"), resolve(assets, "public"), { recursive: true });
if (product !== "compat")
  writeFileSync(resolve(destination, "server.js"), `require("./apps/${product}/server.js");\n`);
