import { api } from "@/lib/api";

export type PublicConfig = {
  meta_ads_enabled: boolean;
  ai_creative_enabled: boolean;
  meta_publish_enabled: boolean;
};

let cached: PublicConfig | null = null;

export async function getPublicConfig() {
  if (cached) return cached;
  cached = await api<PublicConfig>("config/");
  return cached;
}
