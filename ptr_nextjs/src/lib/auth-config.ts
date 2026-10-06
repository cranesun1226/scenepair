/** Match Django environ's boolean interpretation for the shared runtime flag. */
export function unifiedAuthEnabled(value = process.env.UNIFIED_AUTH_ENABLED): boolean {
  const normalized = (value || "").trim();
  if (/^[+-]?\d(?:_?\d)*$/.test(normalized)) {
    return BigInt(normalized.replaceAll("_", "")) !== BigInt(0);
  }
  return /^(true|on|ok|y|yes)$/i.test(normalized);
}
