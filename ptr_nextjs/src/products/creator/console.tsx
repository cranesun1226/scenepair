import { redirect } from "next/navigation";
import { CreatorApp } from "./app";
import { needsSignupCompletion, signupCompletionUrl } from "@/lib/signup-routing";
import { SURFACE_URLS } from "@/lib/surface";
import { productTabPath, productQuery, type EntryParams } from "@/lib/product-routing";
import { productSession } from "./session";

export async function CreatorWorkspace({
  params,
  tab = "workspace",
  connecting = false,
}: {
  params: EntryParams;
  tab?: string;
  connecting?: boolean;
}) {
  const me = await productSession();
  const target = connecting
    ? "/onboarding/channel"
    : productTabPath("creator", params.tab || tab) + productQuery(params);
  if (me && !me.user) redirect(`/login?${new URLSearchParams({ next: target })}`);
  if (needsSignupCompletion(me)) redirect(signupCompletionUrl(target));
  return (
    <CreatorApp
      key={me?.csrf_token || "session-pending"}
      initialSession={me || undefined}
      initialTab={params.tab || tab}
      initialChannelTab={params.channelTab}
      mainHomeUrl={SURFACE_URLS.influencer}
      connecting={connecting}
      notice={params.notice}
    />
  );
}
