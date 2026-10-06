import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

// Keep generated QA evidence outside the repository and isolate worker processes.
export const artifactDirectory = mkdtempSync(join(tmpdir(), "porturun-e2e-"));
