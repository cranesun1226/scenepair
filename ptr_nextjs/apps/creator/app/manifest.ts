import sharedManifest from "@/app/manifest";
export default function manifest() {
  return {
    ...sharedManifest(),
    name: "포투런 인플루언서",
    description:
      "PPL 하는 브랜드 찾기부터 제안·협의까지 포투런에 맡기세요. 인플루언서는 무료이고, PPL 단가는 내가 정해요.",
    start_url: "/console",
  };
}
