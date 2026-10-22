import { unifiedAuthEnabled } from "./auth-config";

export const publicBetaEnabled = () => unifiedAuthEnabled(process.env.PUBLIC_BETA_ENABLED);

/** Retired account entry points never start OAuth or preserve provider secrets in URLs. */
export function betaEntryTarget(path: string): string | null {
  if (["/login", "/signup", "/signup/complete", "/reset-password"].includes(path))
    return "/settings";
  if (path === "/connect" || path.startsWith("/onboarding")) return "/console/channels";
  if (path.startsWith("/payments")) return "/settings";
  return null;
}
