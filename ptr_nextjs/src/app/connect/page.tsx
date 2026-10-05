import { notFound, redirect } from "next/navigation";
import { CreatorConsole } from "@/components/console-entry";
import { needsSignupCompletion, signupCompletionUrl } from "@/lib/signup-routing";
import { getCreatorSession } from "@/lib/server-session";
import { currentSurface, SURFACE_URLS } from "@/lib/surface";

export default async function Connect() {
  if ((await currentSurface()) !== "influencer") notFound();
  if (needsSignupCompletion(await getCreatorSession())) redirect(signupCompletionUrl("/connect"));
  return (
    <CreatorConsole
      mainHomeUrl={SURFACE_URLS.main}
      connecting
      initialSession={(await getCreatorSession()) || undefined}
    />
  );
}
