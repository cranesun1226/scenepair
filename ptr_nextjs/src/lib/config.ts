import { api } from "@/lib/api";

export type PublicConfig = {
  advertiser_kakao_enabled: boolean;
  meta_ads_enabled: boolean;
  ai_creative_enabled: boolean;
  meta_publish_enabled: boolean;
  legacy_receipt_sunset_at: string | null;
};

let cached: PublicConfig | null = null;

export async function getPublicConfig() {
  if (cached) return cached;
  cached = await api<PublicConfig>("config/");
  return cached;
}
