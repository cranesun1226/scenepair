import { HomeSessionRecovery } from "@/components/home-session-recovery";
import { publicPageMetadata } from "@/lib/site";
import { SURFACE_URLS } from "@/lib/surface";
import { redirect } from "next/navigation";
import { BusinessLanding } from "./landing";
import { productTabPath, productQuery, type EntryParams } from "@/lib/product-routing";
import { productSession } from "./session";

export async function AdvertiserHome({ params }: { params: EntryParams }) {
  const me = await productSession();
  if (me?.user)
    redirect(productTabPath("advertiser", params.tab || "workspace") + productQuery(params));
  return (
    <>
      {!me ? (
        <HomeSessionRecovery
          endpoint="business/auth/me/"
          target={productTabPath("advertiser", params.tab || "workspace") + productQuery(params)}
        />
      ) : null}
      <BusinessLanding notice={params.notice} />
    </>
  );
}

export function productHomeMetadata() {
  return publicPageMetadata(
    "PPL 할 유튜버, 단가 보고 고르세요 · 포투런",
    "인플루언서가 직접 정한 PPL 단가를 비교하고 제안부터 협의까지 한곳에서 진행하세요.",
    "/",
    new URL(SURFACE_URLS.advertiser),
  );
}
