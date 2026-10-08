import { HomeSessionRecovery } from "@/components/home-session-recovery";
import { publicPageMetadata } from "@/lib/site";
import { SURFACE_URLS } from "@/lib/surface";
import { redirect } from "next/navigation";
import { CreatorLanding } from "./landing";
import { productTabPath, productQuery, type EntryParams } from "@/lib/product-routing";
import { productSession } from "./session";

export async function CreatorHome({ params }: { params: EntryParams }) {
  const me = await productSession();
  // 대화 링크는 채팅으로, 그 밖에는 홈으로 들어간다.
  const tab = params.tab || (params.thread ? "workspace" : "home");
  if (me?.user) redirect(productTabPath("creator", tab) + productQuery(params));
  return (
    <>
      {!me ? (
        <HomeSessionRecovery
          endpoint="auth/me/"
          target={productTabPath("creator", tab) + productQuery(params)}
        />
      ) : null}
      <CreatorLanding notice={params.notice} />
    </>
  );
}

export function productHomeMetadata() {
  return publicPageMetadata(
    "인플루언서 PPL 영업, 포투런에 맡기세요",
    "PPL 하는 브랜드 찾기부터 제안·협의까지 포투런에 맡기세요. 인플루언서는 무료이고, PPL 단가는 내가 정해요.",
    "/",
    new URL(SURFACE_URLS.influencer),
  );
}
