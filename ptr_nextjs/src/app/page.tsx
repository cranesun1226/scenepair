import type { Metadata } from "next";
import { notFound } from "next/navigation";
import Image from "next/image";
import symbol from "../../public/brand/symbol-color.png";
import { BusinessApp } from "@/components/business-app";
import { CreatorApp } from "@/components/creator-app";
import { PostHogSync } from "@/components/posthog-sync";
import { getBusinessSession, getCreatorSession } from "@/lib/server-session";
import { currentSurface, SURFACE_URLS } from "@/lib/surface";
import { publicPageMetadata, SITE_DESCRIPTION } from "@/lib/site";

export async function generateMetadata(): Promise<Metadata> {
  if (await currentSurface() !== "main") return { robots: { index: false, follow: false } };
  return publicPageMetadata("포투런 | 크리에이터와 브랜드의 광고 협업", SITE_DESCRIPTION, "/");
}

export default async function Home({ searchParams }: { searchParams: Promise<{ notice?: string }> }) {
  const surface = await currentSurface();
  if (surface === "unknown") notFound();
  if (surface === "influencer") return <CreatorApp initialSession={(await getCreatorSession()) || undefined} notice={(await searchParams).notice} />;
  if (surface === "advertiser") return <BusinessApp initialSession={(await getBusinessSession()) || undefined} notice={(await searchParams).notice} />;
  return <><PostHogSync analyticsId={null} surface="main" role={null} /><main id="main" className="entry-page">
    <link rel="preconnect" href={SURFACE_URLS.influencer} />
    <link rel="preconnect" href={SURFACE_URLS.advertiser} />
    <section className="entry-message">
      <Image src={symbol} alt="포투런" className="entry-symbol" sizes="88px" priority />
      <h1>Port U Run</h1>
      <p>인플루언서와 광고주를 연결합니다.</p>
      <div className="entry-options">
        <a className="entry-option entry-option--influencer" href={SURFACE_URLS.influencer}><strong>인플루언서</strong><small>채널을 연결하고 맞는 광고 제안을 받으세요</small></a>
        <a className="entry-option entry-option--advertiser" href={SURFACE_URLS.advertiser}><strong>광고주</strong><small>예산과 조건으로 크리에이터를 찾으세요</small></a>
      </div>
    </section>
  </main></>;
}
