import { metadata as sharedMetadata } from "@/app/layout";
import { SURFACE_URLS } from "@/lib/surface";
export { default, viewport } from "@/app/layout";
export const metadata = {
  ...sharedMetadata,
  metadataBase: new URL(SURFACE_URLS.influencer),
  description:
    "PPL 하는 브랜드 찾기부터 제안·협의까지 포투런에 맡기세요. 인플루언서는 무료이고, PPL 단가는 내가 정해요.",
};
