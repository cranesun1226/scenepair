import sharedManifest from "@/app/manifest";
export default function manifest() {
  return {
    ...sharedManifest(),
    name: "포투런 광고주",
    description:
      "인플루언서가 직접 정한 PPL 단가를 비교하고 제안부터 협의까지 한곳에서 진행하세요.",
    start_url: "/console",
  };
}
