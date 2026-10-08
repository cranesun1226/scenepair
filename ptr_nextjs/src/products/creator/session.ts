import { notFound } from "next/navigation";
import { getCreatorSession } from "@/lib/server-session";
import { currentSurface } from "@/lib/surface";

export async function productSession() {
  if ((await currentSurface()) !== "influencer") notFound();
  return getCreatorSession();
}
