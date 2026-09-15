import { notFound } from "next/navigation";
import { CreatorApp } from "@/components/creator-app";
import { currentSurface, SURFACE_URLS } from "@/lib/surface";

export default async function Home({ searchParams }: { searchParams: Promise<{ notice?: string }> }) {
  const surface = await currentSurface();
  if (surface === "unknown") notFound();
  if (surface === "influencer") return <CreatorApp notice={(await searchParams).notice} />;
  return <main id="main" className="entry-page">
    {surface === "advertiser" ? <section className="entry-message">
      <h1>광고주 서비스를<br />준비하고 있습니다.</h1>
      <p>유튜버와 브랜드가 만나는 새로운 포투런.<br />광고주 서비스는 곧 이곳에서 시작합니다.</p>
      <a className="button primary" href={SURFACE_URLS.main}>포투런 메인으로</a>
    </section> : <section className="entry-message">
      <h1>유튜버와 브랜드가<br />만나는 포투런</h1>
      <p>내 채널의 가능성을 확인하고,<br />함께할 다음 기회를 준비하세요.</p>
      <div className="entry-options">
        <a className="entry-option" href={SURFACE_URLS.influencer}><span>인플루언서</span><strong>내 YouTube 채널 분석하기</strong><span>Google 계정으로 시작하기 <span aria-hidden="true">↗</span></span></a>
        <a className="entry-option" href={SURFACE_URLS.advertiser}><span>광고주</span><strong>우리 브랜드와 맞는 유튜버 만나기</strong><span>광고주 서비스로 이동 <span aria-hidden="true">↗</span></span></a>
      </div>
    </section>}
  </main>;
}
