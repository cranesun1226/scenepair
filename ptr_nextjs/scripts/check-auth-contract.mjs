import { unifiedAuthEnabled } from "../src/lib/auth-config.ts";

if (!unifiedAuthEnabled()) process.exit(1);
console.log("unified-auth-v1");
