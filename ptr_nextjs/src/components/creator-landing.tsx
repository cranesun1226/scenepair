import Link from "next/link";
import { Brand } from "./brand";
import { HomeAuth } from "./home-auth";
import { MainFooter } from "./main-footer";
import { PostHogSync } from "./posthog-sync";
import { SURFACE_URLS } from "@/lib/surface";
import "@/app/creator-landing.css";

export const CREATOR_HOME_TITLE = "내 채널에 맞는 PPL, 조건은 내가 정해요";
const creatorSteps = [
  [
    "카카오로 가입하고 YouTube 연결",
    "카카오 계정으로 가입한 뒤 내 YouTube 채널을 연결해요. 채널 정보와 분석을 협업 프로필에 담을 수 있어요.",
  ],
  [
    "희망 보수와 제작 범위 등록",
    "PPL 형식, 희망 보수, 제작 범위를 정해요. 광고주에게 제공할 채널 분석 범위도 직접 선택해요.",
  ],
  [
    "기업 정보를 확인하고 제안",
    "기업 정보와 확인 상태를 살펴봐요. 내 채널과 조건에 맞는 광고주를 탐색하고 협업을 제안해요.",
  ],
  [
    "대화로 조건을 협의하고 진행",
    "광고주와 보수·일정·지급 조건을 협의해요. 제안과 대화를 한곳에서 이어가며 진행 상황을 관리해요.",
  ],
];
const businessSteps = [
  [
    "이메일로 가입하고 기업 확인",
    "이메일 인증으로 가입한 뒤 기업 정보를 등록하고 확인 절차를 진행해요.",
  ],
  [
    "채널과 협업 조건 비교",
    "콘텐츠와 채널 정보, 희망 보수와 제작 범위를 비교해 브랜드에 맞는 상대를 찾아요.",
  ],
  [
    "협업 제안과 조건 협의",
    "제안을 보내고 대화로 제작 범위·보수·일정을 협의해요. 진행 상황도 한곳에서 관리해요.",
  ],
];
export function CreatorLanding({ notice }: { notice?: string }) {
  return <ServiceLanding role="creator" notice={notice} />;
}
export function BusinessLanding({ notice }: { notice?: string }) {
  return <ServiceLanding role="business" notice={notice} />;
}
function ServiceLanding({ role, notice }: { role: "creator" | "business"; notice?: string }) {
  const creator = role === "creator";
  const steps = creator ? creatorSteps : businessSteps;
  const alternateUrl = creator ? SURFACE_URLS.advertiser : SURFACE_URLS.influencer;
  return (
    <div className="landing-shell">
      <PostHogSync analyticsId={null} surface={creator ? "influencer" : "advertiser"} role={null} />
      <main id="main" className="creator-landing">
        <header className="creator-landing-nav">
          <Link href="/" className="creator-landing-brand" aria-label="포투런 홈">
            <Brand variant="combined" decorative priority />
          </Link>
          <nav aria-label="홈 메뉴">
            <a href="#how-it-works">협업 시작 방법</a>
            <a href="#start">로그인 · 시작하기</a>
          </nav>
        </header>
        <section className="creator-landing-hero" aria-labelledby="creator-landing-title">
          <div>
            <p className="creator-landing-eyebrow">
              {creator ? "인플루언서를 위한 PPL 플랫폼" : "브랜드를 위한 PPL 플랫폼"}
            </p>
            <h1 id="creator-landing-title">
              {creator ? (
                <>
                  내 채널에 맞는 PPL,
                  <br />
                  <span>조건은 내가 정해요.</span>
                </>
              ) : (
                <>
                  브랜드에 맞는 채널,
                  <br />
                  <span>협업을 한곳에서.</span>
                </>
              )}
            </h1>
            <p className="creator-landing-intro">
              {creator
                ? "내 콘텐츠로 수익을 만들기 위한 첫걸음. 기업 정보를 확인하고 브랜드를 찾아, 원하는 보수와 제작 조건으로 협업을 제안해요."
                : "채널과 제작 조건을 비교하고, 브랜드에 맞는 인플루언서에게 제안해요. 대화와 진행 관리까지 한곳에서 이어가요."}
            </p>
            {creator ? (
              <p className="creator-landing-terms">
                협업 성사와 수익은 보장되지 않아요. 보수와 지급 조건은 광고주와 직접 협의해요.
              </p>
            ) : (
              <p className="creator-landing-pricing">
                기업 확인 후 협업을 시작해요. 채널 이용권의 비용과 제공 범위는{" "}
                <a href="/pricing">상품 안내</a>에서 확인해요.
              </p>
            )}
            <div id="start" tabIndex={-1}>
              {creator ? (
                <p className="creator-landing-free">인플루언서는 무료 · 카카오 계정으로 시작</p>
              ) : null}
              <HomeAuth notice={notice} fixedRole={role} alternateServiceUrl={alternateUrl} />
              {creator ? (
                <p className="creator-landing-account-help">
                  이메일로 가입한 인플루언서 계정이 있나요?{" "}
                  <a href="mailto:leehaksun@porturun.com">계정 이용 문의</a>
                </p>
              ) : null}
            </div>
          </div>
          <aside className="creator-landing-art" aria-labelledby="creator-profile-title">
            <div className="creator-landing-profile">
              <p className="creator-landing-eyebrow">{creator ? "프로필 안내" : "협업 준비"}</p>
              <h2 id="creator-profile-title">
                {creator ? "협업 프로필에 담기는 정보" : "제안 전에 확인할 정보"}
              </h2>
              <dl>
                <div>
                  <dt>콘텐츠</dt>
                  <dd>채널 정보와 제작 방식</dd>
                </div>
                <div>
                  <dt>협업 조건</dt>
                  <dd>희망 보수와 제작 범위</dd>
                </div>
                <div>
                  <dt>{creator ? "분석 공유" : "채널 분석"}</dt>
                  <dd>{creator ? "내가 선택하는 제공 범위" : "인플루언서가 제공한 분석"}</dd>
                </div>
              </dl>
              <p>
                {creator
                  ? "내 프로필을 준비하고 광고주에게 제안해요."
                  : "제공 범위와 비용을 확인하고 채널을 비교해요."}
              </p>
            </div>
          </aside>
        </section>
        <section
          id="how-it-works"
          className="creator-landing-benefits"
          aria-labelledby="creator-benefits-title"
        >
          <h2 id="creator-benefits-title">가입 후, 이렇게 시작해요</h2>
          <ol className="creator-landing-benefit-grid">
            {steps.map(([title, body], index) => (
              <li key={title}>
                <span className="creator-landing-step" aria-hidden="true">
                  {index + 1}
                </span>
                <h3>{title}</h3>
                <p>{body}</p>
              </li>
            ))}
          </ol>
        </section>
      </main>
      <MainFooter
        serviceLink={{
          href: alternateUrl,
          label: creator ? "광고주 서비스를 찾으시나요?" : "인플루언서 서비스로 이동",
        }}
      />
    </div>
  );
}
