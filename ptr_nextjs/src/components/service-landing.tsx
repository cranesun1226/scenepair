import Link from "next/link";
import { Fragment } from "react";
import { Brand } from "./brand";
import { HomeAuth } from "./home-auth";
import { KakaoSymbol } from "./kakao-symbol";
import { LandingDemo } from "./landing-demo";
import { LandingMotion } from "./landing-motion";
import { LandingIcon, revealOrder, type LandingIconName } from "./landing-parts";
import { LandingStory, type Story } from "./landing-story";
import { MainFooter } from "./main-footer";
import { HomeStructuredData } from "./home-structured-data";
import { PostHogSync } from "./posthog-sync";
import { SURFACE_URLS } from "@/lib/surface";
import "@/app/creator-landing.css";

type Role = "creator" | "business";
export type LandingContent = {
  badge: string;
  title: [string, string];
  lead: [string, string];
  navStart: string;
  story: Story;
  split: {
    title: string;
    usLabel: string;
    us: [LandingIconName, string, string][];
    meLabel: string;
    me: string[];
    note: string;
  };
  steps: [string, string][];
  stepsNext: string;
  final: { title: string; cta: string };
};

function Lines({ text }: { text: string }) {
  return text.split("\n").map((line, index) => (
    <Fragment key={line}>
      {index ? <br /> : null}
      {line}
    </Fragment>
  ));
}

export function ServiceLanding({
  role,
  content,
  notice,
  beta = false,
}: {
  role: Role;
  content: LandingContent;
  notice?: string;
  beta?: boolean;
}) {
  const creator = role === "creator";
  const alternateUrl = creator ? SURFACE_URLS.advertiser : SURFACE_URLS.influencer;
  return (
    <div className="landing-shell" data-landing="">
      <HomeStructuredData origin={creator ? SURFACE_URLS.influencer : SURFACE_URLS.advertiser} />
      <PostHogSync analyticsId={null} surface={creator ? "influencer" : "advertiser"} role={null} />
      <LandingMotion />
      <header className="landing-header">
        <div className="landing-wrap landing-header-inner">
          <Link href="/" className="landing-brand" aria-label="포투런 홈">
            <Brand variant="combined" tone="reverse" decorative priority />
          </Link>
          <nav aria-label="홈 메뉴" className="landing-header-nav">
            <a href={beta ? "/console/review" : "#start"} className="landing-header-link">
              {beta ? "영상 검수" : "로그인"}
            </a>
            <a href={beta ? "/console" : "#start"} className="landing-header-cta">
              {content.navStart}
            </a>
          </nav>
        </div>
      </header>
      <main id="main" className="landing">
        <div className="landing-hero-band" data-landing-hero="">
          <section className="landing-wrap landing-hero" aria-labelledby="landing-title">
            <div className="landing-hero-copy">
              <p className="landing-badge">
                <span className="landing-badge-dot" aria-hidden="true" />
                {content.badge}
              </p>
              <h1 id="landing-title" className="landing-title">
                {content.title[0]}
                <br />
                <span className="landing-title-accent">{content.title[1]}</span>
              </h1>
              <p className="landing-lead">
                {content.lead[0]}
                <br />
                <strong>{content.lead[1]}</strong>
              </p>
              <div id="start" className={`landing-auth landing-auth--${role}`} tabIndex={-1}>
                {beta ? (
                  <Link href="/console" className="landing-cta landing-cta--ink">
                    둘러보기 <LandingIcon name="arrow" />
                  </Link>
                ) : (
                  <HomeAuth
                    notice={notice}
                    fixedRole={role}
                    alternateServiceUrl={alternateUrl}
                    variant="landing"
                  />
                )}
              </div>
            </div>
            <LandingStory story={content.story} />
          </section>
        </div>

        <section className="landing-section" aria-labelledby="landing-split-title">
          <div className="landing-wrap">
            <p className="landing-kicker" data-reveal="">
              맡기면 이렇게 돼요
            </p>
            <h2
              id="landing-split-title"
              className="landing-heading"
              data-reveal=""
              style={revealOrder(1)}
            >
              <Lines text={content.split.title} />
            </h2>
            <div className="landing-split">
              <article
                className="landing-split-card landing-split-card--us"
                data-reveal=""
                style={revealOrder(2)}
              >
                <h3 className="landing-split-label">
                  <Brand
                    variant="symbol"
                    tone="reverse"
                    decorative
                    className="landing-split-symbol"
                  />
                  {content.split.usLabel}
                </h3>
                <ul>
                  {content.split.us.map(([icon, title, body]) => (
                    <li key={title}>
                      <span className="landing-split-icon">
                        <LandingIcon name={icon} />
                      </span>
                      <span>
                        <strong>{title}</strong>
                        <span>{body}</span>
                      </span>
                    </li>
                  ))}
                </ul>
              </article>
              <article
                className="landing-split-card landing-split-card--me"
                data-reveal=""
                style={revealOrder(3)}
              >
                <h3 className="landing-split-label">{content.split.meLabel}</h3>
                <ol>
                  {content.split.me.map((item) => (
                    <li key={item}>{item}</li>
                  ))}
                </ol>
                <p className="landing-split-note">{content.split.note}</p>
              </article>
            </div>
          </div>
        </section>

        <div className="landing-demo-band">
          <section
            className="landing-wrap landing-section landing-demo"
            aria-labelledby="landing-demo-title"
          >
            <LandingDemo role={role} />
          </section>
        </div>

        <section
          id="how-it-works"
          className="landing-section"
          aria-labelledby="landing-steps-title"
        >
          <div className="landing-wrap">
            <p className="landing-kicker" data-reveal="">
              시작 방법
            </p>
            <h2
              id="landing-steps-title"
              className="landing-heading"
              data-reveal=""
              style={revealOrder(1)}
            >
              3단계면 준비 끝
            </h2>
            <ol className="landing-steps">
              {content.steps.map(([title, body], index) => (
                <li key={title} data-reveal="" style={revealOrder(index + 2)}>
                  <span className="landing-step-number" aria-hidden="true">
                    {index + 1}
                  </span>
                  <span className="landing-step-text">
                    <strong>{title}</strong>
                    <span>{body}</span>
                  </span>
                </li>
              ))}
            </ol>
            <a href="#start" className="landing-steps-next" data-reveal="" style={revealOrder(5)}>
              {content.stepsNext}
              <LandingIcon name="arrow" />
            </a>
          </div>
        </section>

        <div className="landing-wrap">
          <section
            className="landing-final"
            aria-labelledby="landing-final-title"
            data-landing-final=""
            data-reveal=""
          >
            <h2 id="landing-final-title" className="landing-heading">
              <Lines text={content.final.title} />
            </h2>
            <a href={beta ? "/console" : "#start"} className="landing-cta landing-cta--ink">
              {content.final.cta}
              <LandingIcon name="arrow" />
            </a>
          </section>
        </div>
      </main>
      <MainFooter
        serviceLink={
          beta
            ? undefined
            : {
                href: alternateUrl,
                label: creator ? "광고주 서비스를 찾으시나요?" : "인플루언서 서비스로 이동",
              }
        }
      />
      <div className="landing-sticky" data-landing-sticky="" data-visible="false" inert>
        {beta ? (
          <Link href="/console" className="landing-cta landing-cta--ink">
            둘러보기
          </Link>
        ) : creator ? (
          <button type="button" className="button kakao-button" data-landing-kakao="">
            <KakaoSymbol />
            카카오 로그인
          </button>
        ) : (
          <a href={beta ? "/console" : "#start"} className="landing-cta landing-cta--ink">
            {content.final.cta}
          </a>
        )}
      </div>
    </div>
  );
}
