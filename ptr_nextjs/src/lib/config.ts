import { api } from "@/lib/api";

export type PublicConfig = {
  meta_ads_configured: boolean;
  ai_creative_enabled: boolean;
  ai_creative_available: boolean;
  seed_preparation_enabled: boolean;
  meta_publish_configured: boolean;
};

let cached: PublicConfig | null = null;

export async function getPublicConfig() {
  if (cached) return cached;
  cached = await api<PublicConfig>("config/");
  return cached;
}
