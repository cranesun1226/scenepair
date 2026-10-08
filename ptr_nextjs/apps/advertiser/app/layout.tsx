import { metadata as sharedMetadata } from "@/app/layout";
import { SURFACE_URLS } from "@/lib/surface";
export { default, viewport } from "@/app/layout";
export const metadata = {
  ...sharedMetadata,
  metadataBase: new URL(SURFACE_URLS.advertiser),
  description: "인플루언서가 직접 정한 PPL 단가를 비교하고 제안부터 협의까지 한곳에서 진행하세요.",
};
