import { Brand } from "./brand";
import { HomeAuth } from "./home-auth";
import { MainFooter } from "./main-footer";
import { PostHogSync } from "./posthog-sync";
import { SURFACE_URLS } from "@/lib/surface";
import "@/app/creator-landing.css";

const benefits = [
  [
    "신뢰",
    "신뢰할 수 있는 정보로",
    "기업 정보와 확인 상태를 살펴보고, 함께할 광고주를 직접 선택하세요.",
  ],
  [
    "PPL 매칭",
    "내 채널에 맞는 PPL을",
    "광고주를 탐색하고 내 콘텐츠와 협업 조건에 맞는 브랜드에 제안하세요.",
  ],
  [
    "수익 기회",
    "더 좋은 수익 조건으로",
    "희망 보수와 제작 범위를 정하고, 대화로 조건을 협의해 협업을 이어가세요.",
  ],
];
export function CreatorLanding({ notice }: { notice?: string }) {
  return (
    <>
      <PostHogSync analyticsId={null} surface="influencer" role={null} />
      <main id="main" className="creator-landing">
        <header className="creator-landing-nav">
          <Brand variant="combined" priority />
          <nav aria-label="홈 메뉴">
            <a href="#how-it-works">협업 시작 방법</a>
            <a href="#start">로그인 · 시작하기</a>
          </nav>
        </header>
        <section className="creator-landing-hero" aria-labelledby="creator-landing-title">
          <div>
            <p className="creator-landing-eyebrow">콘텐츠의 가치를 수익 기회로 · PORTURUN</p>
            <h1 id="creator-landing-title">
              당신다운 콘텐츠.
              <br />
              <span>더 좋은 PPL 수익 기회.</span>
            </h1>
            <p className="creator-landing-intro">
              내 채널에 맞는 브랜드를 만나고, 내 가치를 담은 조건으로 협업하세요. 신뢰할 수 있는
              정보부터 PPL 제안과 보수 협의까지, 포투런에서 시작합니다.
            </p>
            <div id="start" tabIndex={-1}>
              <HomeAuth notice={notice} fixedRole="creator" />
            </div>
            <p className="creator-landing-free">인플루언서는 무료로 이용합니다.</p>
          </div>
          <aside className="creator-landing-art" aria-label="협업 프로필 구성 예시">
            <p className="creator-landing-art-title">
              YOUR CONTENT.
              <br />
              YOUR VALUE.
            </p>
            <div className="creator-landing-profile">
              <p className="creator-landing-eyebrow">협업 프로필 구성 예시</p>
              <h2>
                내 채널의 가치를,
                <br />
                내가 정한 조건으로.
              </h2>
              <dl>
                <div>
                  <dt>콘텐츠</dt>
                  <dd>내 채널과 제작 방식</dd>
                </div>
                <div>
                  <dt>희망 보수</dt>
                  <dd>내가 정하는 협업 조건</dd>
                </div>
                <div>
                  <dt>분석 공유</dt>
                  <dd>내가 선택하는 제공 범위</dd>
                </div>
              </dl>
              <p> YouTube 채널을 연결하고 브랜드에 보여줄 협업 프로필을 준비하세요.</p>
            </div>
            <p className="creator-landing-art-caption">크리에이터의 선택에서 시작하는 협업</p>
          </aside>
        </section>
        <section
          id="how-it-works"
          className="creator-landing-benefits"
          aria-labelledby="creator-benefits-title"
        >
          <p className="creator-landing-eyebrow">신뢰 → 매칭 → 수익 기회</p>
          <h2 id="creator-benefits-title">좋은 협업이, 다음 수익으로 이어지도록.</h2>
          <div className="creator-landing-benefit-grid">
            {benefits.map(([label, title, body], index) => (
              <article key={label}>
                <p className="creator-landing-eyebrow">
                  0{index + 1} · {label}
                </p>
                <h3>{title}</h3>
                <p>{body}</p>
              </article>
            ))}
          </div>
          <p className="creator-landing-terms">
            협업 보수와 지급 조건은 광고주와 직접 협의합니다. 포투런은 협업 성사나 수익을 보장하지
            않습니다.
          </p>
        </section>
        <div className="creator-landing-advertiser">
          <p>브랜드를 위한 협업도 준비되어 있어요.</p>
          <a href={SURFACE_URLS.advertiser}>광고주 서비스를 찾으시나요? →</a>
        </div>
      </main>
      <MainFooter />
    </>
  );
}
