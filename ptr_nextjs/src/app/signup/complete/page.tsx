import { notFound, redirect } from "next/navigation";
import { SignupCompletion } from "@/components/signup-completion";
import { getBusinessSession, getCreatorSession } from "@/lib/server-session";
import { needsSignupCompletion, signupReturnTarget } from "@/lib/signup-routing";
import { productReturnTarget } from "@/lib/product-routing";
import { currentSurface } from "@/lib/surface";

export const metadata = { robots: { index: false, follow: false } };
export default async function Complete({
  searchParams,
}: {
  searchParams: Promise<{ next?: string }>;
}) {
  const surface = await currentSurface();
  if (surface !== "influencer" && surface !== "advertiser") notFound();
  const role = surface === "advertiser" ? "business" : "creator";
  const session = role === "business" ? await getBusinessSession() : await getCreatorSession();
  const requested = signupReturnTarget((await searchParams).next);
  const target =
    requested.split("?")[0] === "/"
      ? requested
      : productReturnTarget(role === "business" ? "advertiser" : "creator", requested);
  if (session && !session.user) redirect("/");
  if (session && !needsSignupCompletion(session)) redirect(target);
  return <SignupCompletion role={role} initialSession={session || undefined} next={target} />;
}
