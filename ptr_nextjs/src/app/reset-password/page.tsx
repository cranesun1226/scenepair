import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { ResetPasswordForm } from "@/components/reset-password-form";
import { currentSurface, SURFACE_URLS } from "@/lib/surface";

export async function generateMetadata(): Promise<Metadata> {
  return { robots: { index: false, follow: false } };
}

export default async function ResetPasswordPage({
  searchParams,
}: {
  searchParams: Promise<{ uid?: string; token?: string }>;
}) {
  if ((await currentSurface()) !== "advertiser") notFound();
  const { uid, token } = await searchParams;
  return <ResetPasswordForm mainHomeUrl={SURFACE_URLS.advertiser} uid={uid} token={token} />;
}
