import { HomeSessionRecovery } from "@/components/home-session-recovery";
import { publicPageMetadata } from "@/lib/site";
import { SURFACE_URLS } from "@/lib/surface";
import { redirect } from "next/navigation";
import { CreatorLanding } from "./landing";
import { productTabPath, productQuery, type EntryParams } from "@/lib/product-routing";
import { productSession } from "./session";
import { publicBetaEnabled } from "@/lib/public-beta";
import { BetaLanding } from "@/components/beta-landing";

export async function CreatorHome({ params }: { params: EntryParams }) {
  if (publicBetaEnabled()) {
    if (params.thread || params.tab === "workspace") redirect("/console/chat");
    return <BetaLanding />;
  }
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
  if (publicBetaEnabled())
    return publicPageMetadata(
      "포투런 공개 베타 · 로그인 없이 둘러보기",
      "PPL 영상과 광고주를 로그인 없이 둘러보세요. 채팅·제안·채널 연결은 준비 중이며, 이메일로 출시 알림을 신청할 수 있어요.",
      "/",
      new URL(SURFACE_URLS.influencer),
    );
  return publicPageMetadata(
    "인플루언서 PPL 영업, 포투런에 맡기세요",
    "PPL 하는 브랜드 찾기부터 제안·협의까지 포투런에 맡기세요. 인플루언서는 무료이고, PPL 단가는 내가 정해요.",
    "/",
    new URL(SURFACE_URLS.influencer),
  );
}
