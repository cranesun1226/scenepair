import { notFound } from "next/navigation";
import { CreatorConsole } from "@/components/console-entry";
import { getCreatorSession } from "@/lib/server-session";
import { currentSurface, SURFACE_URLS } from "@/lib/surface";

export default async function Connect() {
  if (await currentSurface() !== "influencer") notFound();
  return <CreatorConsole mainHomeUrl={SURFACE_URLS.main} connecting initialSession={(await getCreatorSession()) || undefined} />;
}
