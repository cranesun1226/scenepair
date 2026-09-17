import { notFound } from "next/navigation";
import { CreatorApp } from "@/components/creator-app";
import { getCreatorSession } from "@/lib/server-session";
import { currentSurface, SURFACE_URLS } from "@/lib/surface";

export default async function Connect() {
  if (await currentSurface() !== "influencer") notFound();
  return <CreatorApp connecting initialSession={(await getCreatorSession()) || undefined} mainSiteUrl={SURFACE_URLS.main} />;
}
