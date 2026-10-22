import { redirect } from "next/navigation";
import { CreatorApp } from "./app";
import { needsSignupCompletion, signupCompletionUrl } from "@/lib/signup-routing";
import { SURFACE_URLS } from "@/lib/surface";
import { productTabPath, productQuery, type EntryParams } from "@/lib/product-routing";
import { productSession } from "./session";
import { publicBetaEnabled } from "@/lib/public-beta";
import { BetaWorkspace } from "@/components/beta-workspace";

export async function CreatorWorkspace({
  params,
  tab = "home",
  connecting = false,
}: {
  params: EntryParams;
  tab?: string;
  connecting?: boolean;
}) {
  // 홈 이전의 대화 링크(`/console?thread=`)는 채팅으로 연다.
  const resolved = params.tab || (tab === "home" && params.thread ? "workspace" : tab);
  if (publicBetaEnabled())
    return (
      <BetaWorkspace
        initialTab={connecting ? "channel" : resolved}
        initialSearch={productQuery(params)}
      />
    );
  const me = await productSession();
  if (resolved === "market" && params.show === "videos") {
    const search = new URLSearchParams();
    if (params.q) search.set("home_q", params.q);
    if (params.advertiser) search.set("advertiser", params.advertiser);
    redirect(`/console${search.size ? `?${search}` : ""}`);
  }
  const target = connecting
    ? "/onboarding/channel"
    : productTabPath("creator", resolved) + productQuery(params);
  if (me && !me.user) redirect(`/login?${new URLSearchParams({ next: target })}`);
  if (needsSignupCompletion(me)) redirect(signupCompletionUrl(target));
  return (
    <CreatorApp
      key={me?.csrf_token || "session-pending"}
      initialSession={me || undefined}
      initialTab={resolved}
      initialChannelTab={params.channelTab}
      initialPeriod={params.period}
      initialSearch={productQuery(params)}
      mainHomeUrl={SURFACE_URLS.influencer}
      connecting={connecting}
      notice={params.notice}
    />
  );
}
