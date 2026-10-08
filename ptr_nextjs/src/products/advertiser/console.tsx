import { redirect } from "next/navigation";
import { BusinessApp } from "./app";
import { needsSignupCompletion, signupCompletionUrl } from "@/lib/signup-routing";
import { SURFACE_URLS } from "@/lib/surface";
import { productTabPath, productQuery, type EntryParams } from "@/lib/product-routing";
import { productSession } from "./session";

export async function AdvertiserWorkspace({
  params,
  tab = "workspace",
}: {
  params: EntryParams;
  tab?: string;
}) {
  const me = await productSession();
  const target = productTabPath("advertiser", params.tab || tab) + productQuery(params);
  if (me && !me.user) redirect(`/login?${new URLSearchParams({ next: target })}`);
  if (needsSignupCompletion(me)) redirect(signupCompletionUrl(target));
  return (
    <BusinessApp
      key={me?.csrf_token || "session-pending"}
      initialSession={me || undefined}
      initialTab={params.tab || tab}
      mainHomeUrl={SURFACE_URLS.advertiser}
      notice={params.notice}
    />
  );
}
