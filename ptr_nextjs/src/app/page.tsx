import type { Metadata } from "next";
import { CreatorLanding } from "@/components/creator-landing";
import { HomeAuth } from "@/components/home-auth";
import { unifiedAuthEnabled } from "@/lib/auth-config";
import { cookies } from "next/headers";
import { notFound, redirect } from "next/navigation";
import { Brand } from "@/components/brand";
import { BusinessConsole, CreatorConsole } from "@/components/console-entry";
import { MainFooter } from "@/components/main-footer";
import { PostHogSync } from "@/components/posthog-sync";
import { getBusinessSession, getCreatorSession } from "@/lib/server-session";
import { needsSignupCompletion, signupCompletionUrl } from "@/lib/signup-routing";
import { STAMP_COOKIE, parseStampRoles } from "@/lib/stamp";
import { currentSurface, influencerMain, isPublicSurface, SURFACE_URLS } from "@/lib/surface";
import { publicPageMetadata, SITE_DESCRIPTION } from "@/lib/site";

export async function generateMetadata(): Promise<Metadata> {
  if (!(await isPublicSurface())) return { robots: { index: false, follow: false } };
  return publicPageMetadata("포투런 | 내 채널에 맞는 광고 협업", SITE_DESCRIPTION, "/");
}

export default async function Home({
  searchParams,
}: {
  searchParams: Promise<{ notice?: string; select?: string; tab?: string; channelTab?: string }>;
}) {
  const surface = await currentSurface();
  if (surface === "unknown") notFound();
  const params = await searchParams;
  if (surface === "influencer" || surface === "advertiser") {
    const session =
      surface === "influencer" ? await getCreatorSession() : await getBusinessSession();
    if (unifiedAuthEnabled() && !session?.user && !influencerMain && !params.notice)
      redirect(SURFACE_URLS.main);
    if (unifiedAuthEnabled() && !session?.user && influencerMain) {
      const creator = surface === "influencer";
      if (creator) return <CreatorLanding notice={params.notice} />;
      return (
        <>
          <PostHogSync analyticsId={null} surface={surface} role={null} />
          <main id="main" className="entry-page entry-page--auth">
            <section className="entry-message">
              <Brand variant="combined" className="entry-logo" priority />
              <p className="enrollment-status">
                {creator ? "인플루언서를 위한 포투런" : "포투런 광고주 서비스"}
              </p>
              <h1>
                {creator
                  ? "내 채널에 맞는 광고 협업을 시작하세요"
                  : "브랜드에 맞는 인플루언서를 만나세요"}
              </h1>
              <p>
                {creator
                  ? "YouTube 채널을 연결하고 협업 조건을 등록하세요. 광고주를 탐색하고 제안부터 대화, 진행 관리까지 이어갈 수 있습니다."
                  : "채널과 협업 조건을 비교하고, 제안부터 대화와 진행 관리까지 한곳에서 이어가세요."}
              </p>
              <p className="field-hint">
                {creator
                  ? "인플루언서는 무료로 이용합니다. 채널 분석의 광고주 제공 범위는 직접 선택합니다."
                  : "기업 확인 후 협업을 시작할 수 있습니다. 채널 이용권의 비용과 제공 범위는 상품 안내에서 확인하세요."}
              </p>
              <a
                className="enrollment-link"
                href={creator ? SURFACE_URLS.advertiser : SURFACE_URLS.influencer}
              >
                {creator ? "광고주 서비스를 찾으시나요?" : "인플루언서 서비스로 이동"} →
              </a>
            </section>
            <HomeAuth notice={params.notice} fixedRole={creator ? "creator" : "business"} />
          </main>
          <MainFooter />
        </>
      );
    }
    if (needsSignupCompletion(session))
      redirect(
        signupCompletionUrl(
          "/?" +
            new URLSearchParams(
              Object.entries(params).filter(
                (entry): entry is [string, string] => typeof entry[1] === "string",
              ),
            ).toString(),
        ),
      );
  }
  if (surface === "influencer")
    return (
      <CreatorConsole
        initialTab={params.tab}
        initialChannelTab={params.channelTab}
        mainHomeUrl={SURFACE_URLS.main}
        initialSession={(await getCreatorSession()) || undefined}
        notice={params.notice}
      />
    );
  if (surface === "advertiser")
    return (
      <BusinessConsole
        initialTab={params.tab}
        mainHomeUrl={influencerMain ? SURFACE_URLS.advertiser : SURFACE_URLS.main}
        initialSession={(await getBusinessSession()) || undefined}
        notice={params.notice}
      />
    );
  if (unifiedAuthEnabled()) {
    return (
      <>
        <PostHogSync analyticsId={null} surface="main" role={null} />
        <main id="main" className="entry-page entry-page--auth">
          <link rel="preconnect" href={SURFACE_URLS.influencer} />
          <link rel="preconnect" href={SURFACE_URLS.advertiser} />
          <section className="entry-message">
            <Brand variant="combined" className="entry-logo" priority />
            <h1>PPL 매칭 서비스</h1>
            <p>
              인플루언서와 광고주를 연결합니다.
              <br />
              파트너 탐색부터 조건 협의, 진행 관리까지.
            </p>
          </section>
          <HomeAuth notice={params.notice} />
        </main>
        <MainFooter />
      </>
    );
  }
  // 단일 역할 힌트만 자동 이동한다. 겸업·없음·손상은 선택 화면이 기본이다.
  if (!params.select) {
    const roles = parseStampRoles((await cookies()).get(STAMP_COOKIE)?.value);
    if (roles.length === 1)
      redirect(roles[0] === "creator" ? SURFACE_URLS.influencer : SURFACE_URLS.advertiser);
  }
  return (
    <>
      <PostHogSync analyticsId={null} surface="main" role={null} />
      <main id="main" className="entry-page">
        <link rel="preconnect" href={SURFACE_URLS.influencer} />
        <link rel="preconnect" href={SURFACE_URLS.advertiser} />
        <section className="entry-message">
          <Brand variant="combined" className="entry-logo" priority />
          <h1>PPL 매칭 서비스</h1>
          <p>
            인플루언서와 광고주를 연결합니다.
            <br />
            파트너 탐색부터 조건 협의, 진행 관리까지.
          </p>
          <div className="entry-options">
            <a className="entry-option entry-option--influencer" href={SURFACE_URLS.influencer}>
              <strong>인플루언서</strong>
              <small>내 채널에 맞는 협업을 시작하세요</small>
              <span className="entry-option-action">
                광고 제안 받기 <span aria-hidden="true">→</span>
              </span>
            </a>
            <a
              className="entry-option entry-option--advertiser"
              href={`${SURFACE_URLS.advertiser}/?auth=signup`}
            >
              <strong>광고주</strong>
              <small>예산과 조건에 맞는 상대를 만나세요</small>
              <span className="entry-option-action">
                인플루언서 찾기 <span aria-hidden="true">→</span>
              </span>
            </a>
          </div>
          <div className="entry-returning">
            <span>이미 가입하셨나요?</span>
            <a href={SURFACE_URLS.influencer}>인플루언서 로그인</a>
            <a href={`${SURFACE_URLS.advertiser}/?auth=login`}>광고주 로그인</a>
          </div>
        </section>
      </main>
      <MainFooter />
    </>
  );
}
