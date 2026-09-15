import { notFound } from "next/navigation";
import Image from "next/image";
import symbol from "../../public/brand/symbol-color.png";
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
      <Image src={symbol} alt="포투런" className="entry-symbol" sizes="88px" priority />
      <h1>Port U Run</h1>
      <p>인플루언서와 광고주를 연결합니다.</p>
      <div className="entry-options">
        <a className="entry-option entry-option--influencer" href={SURFACE_URLS.influencer}><strong>인플루언서</strong><span aria-hidden="true">↗</span></a>
        <a className="entry-option entry-option--advertiser" href={SURFACE_URLS.advertiser}><strong>광고주</strong><span aria-hidden="true">↗</span></a>
      </div>
    </section>
  </main>;
}
