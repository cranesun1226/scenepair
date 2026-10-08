import { notFound } from "next/navigation";
import { getBusinessSession } from "@/lib/server-session";
import { currentSurface } from "@/lib/surface";

export async function productSession() {
  if ((await currentSurface()) !== "advertiser") notFound();
  return getBusinessSession();
}
