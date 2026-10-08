import { appendFileSync } from "node:fs";
import { spawnSync } from "node:child_process";

const commands = ["lint", "format:check", "typecheck", "test:unit"];
if (process.argv.includes("--build")) commands.push("build");

for (const command of commands) {
  const started = performance.now();
  const startedAt = new Date().toISOString();
  const result = spawnSync("pnpm", [command], { stdio: "inherit" });
  const status = result.status ?? 1;
  const record = {
    stage: `frontend.${command.replaceAll(":", "-")}`,
    seconds: Number(((performance.now() - started) / 1000).toFixed(3)),
    exit: status,
    started_at: startedAt,
    finished_at: new Date().toISOString(),
    ...(/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/.test(process.env.PORTURUN_RUN_ID || "")
      ? { run_id: process.env.PORTURUN_RUN_ID }
      : {}),
  };
  console.error(`[timing] ${record.stage}: ${record.seconds}s (exit=${status})`);
  if (process.env.PORTURUN_TIMING_FILE) {
    try {
      appendFileSync(process.env.PORTURUN_TIMING_FILE, `${JSON.stringify(record)}\n`, {
        mode: 0o600,
      });
    } catch {
      console.error("[timing] Could not write metrics file");
    }
  }
  if (status !== 0) process.exit(status);
}
