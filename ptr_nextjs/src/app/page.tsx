import type { Metadata } from "next";
import { cookies } from "next/headers";
import { notFound, redirect } from "next/navigation";
import { Brand } from "@/components/brand";
import { BusinessApp } from "@/components/business-app";
import { CreatorApp } from "@/components/creator-app";
import { PostHogSync } from "@/components/posthog-sync";
import { getBusinessSession, getCreatorSession } from "@/lib/server-session";
import { STAMP_COOKIE, parseStampRoles } from "@/lib/stamp";
import { currentSurface, SURFACE_URLS } from "@/lib/surface";
import { publicPageMetadata, SITE_DESCRIPTION } from "@/lib/site";

export async function generateMetadata(): Promise<Metadata> {
  if (await currentSurface() !== "main") return { robots: { index: false, follow: false } };
  return publicPageMetadata("포투런 | 크리에이터와 브랜드의 광고 협업", SITE_DESCRIPTION, "/");
}

export default async function Home({ searchParams }: { searchParams: Promise<{ notice?: string; select?: string }> }) {
  const surface = await currentSurface();
  if (surface === "unknown") notFound();
  const params = await searchParams;
  if (surface === "influencer") return <CreatorApp initialSession={(await getCreatorSession()) || undefined} notice={params.notice} />;
  if (surface === "advertiser") return <BusinessApp initialSession={(await getBusinessSession()) || undefined} notice={params.notice} />;
  // 단일 역할 힌트만 자동 이동한다. 겸업·없음·손상은 선택 화면이 기본이다.
  if (!params.select) {
    const roles = parseStampRoles((await cookies()).get(STAMP_COOKIE)?.value);
    if (roles.length === 1) redirect(roles[0] === "creator" ? SURFACE_URLS.influencer : SURFACE_URLS.advertiser);
  }
  return <><PostHogSync analyticsId={null} surface="main" role={null} /><main id="main" className="entry-page">
    <link rel="preconnect" href={SURFACE_URLS.influencer} />
    <link rel="preconnect" href={SURFACE_URLS.advertiser} />
    <section className="entry-message">
      <Brand variant="combined" className="entry-logo" priority />
      <h1>크리에이터와 브랜드의 협업</h1>
      <p>파트너 탐색부터 조건 협의, 진행 관리까지.</p>
      <div className="entry-options">
        <a className="entry-option entry-option--influencer" href={SURFACE_URLS.influencer}><strong>인플루언서</strong><small>채널을 연결하고 맞는 광고 제안을 받으세요</small></a>
        <a className="entry-option entry-option--advertiser" href={SURFACE_URLS.advertiser}><strong>광고주</strong><small>예산과 조건으로 크리에이터를 찾으세요</small></a>
      </div>
    </section>
  </main></>;
}
