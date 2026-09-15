import { notFound } from "next/navigation";
import { BusinessApp } from "@/components/business-app";
import { CreatorApp } from "@/components/creator-app";
import { currentSurface, SURFACE_URLS } from "@/lib/surface";

export default async function Home({ searchParams }: { searchParams: Promise<{ notice?: string }> }) {
  const surface = await currentSurface();
  if (surface === "unknown") notFound();
  if (surface === "influencer") return <CreatorApp notice={(await searchParams).notice} />;
  if (surface === "advertiser") return <BusinessApp notice={(await searchParams).notice} />;
  return <main id="main" className="entry-page">
    <section className="entry-message">
      <h1>Port U Run</h1>
      <p>인플루언서와 광고주를 연결합니다.</p>
      <div className="entry-options">
        <a className="entry-option" href={SURFACE_URLS.influencer}><strong>인플루언서</strong><span>인플루언서로 시작하기 <span aria-hidden="true">↗</span></span></a>
        <a className="entry-option" href={SURFACE_URLS.advertiser}><strong>광고주</strong><span>광고주로 시작하기 <span aria-hidden="true">↗</span></span></a>
      </div>
    </section>
  </main>;
}
