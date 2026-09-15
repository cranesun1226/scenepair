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
      <h1>유튜버와 브랜드가<br />만나는 포투런</h1>
      <p>내 채널의 가능성을 확인하고,<br />함께할 다음 기회를 준비하세요.</p>
      <div className="entry-options">
        <a className="entry-option" href={SURFACE_URLS.influencer}><span>인플루언서</span><strong>내 YouTube 채널 분석하기</strong><span>Google 계정으로 시작하기 <span aria-hidden="true">↗</span></span></a>
        <a className="entry-option" href={SURFACE_URLS.advertiser}><span>기업</span><strong>우리 브랜드와 맞는 유튜버 만나기</strong><span>기업 서비스로 이동 <span aria-hidden="true">↗</span></span></a>
      </div>
    </section>
  </main>;
}
