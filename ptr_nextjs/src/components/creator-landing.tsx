import Link from "next/link";
import { Fragment, type ReactNode } from "react";
import { Brand } from "./brand";
import { HomeAuth } from "./home-auth";
import { KakaoSymbol } from "./kakao-symbol";
import { LandingDemo } from "./landing-demo";
import { LandingMotion } from "./landing-motion";
import { LandingIcon, revealOrder, type LandingIconName } from "./landing-parts";
import { LandingStory, type Story } from "./landing-story";
import { MainFooter } from "./main-footer";
import { PostHogSync } from "./posthog-sync";
import { SURFACE_URLS } from "@/lib/surface";
import "@/app/creator-landing.css";

export const CREATOR_HOME_TITLE = "인플루언서 PPL 영업, 포투런에 맡기세요";

type Role = "creator" | "business";
type LandingContent = {
  badge: string;
  title: [string, string];
  lead: [string, string];
  hint: string;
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
  faq: [string, ReactNode][];
  final: { title: string; cta: string; fine: string };
};

// 예시 화면의 기업·채널·금액은 가상의 값이며 화면에 "예시 화면"으로 표시한다.
const CONTENT: Record<Role, LandingContent> = {
  creator: {
    badge: "인플루언서는 무료",
    title: ["PPL 영업,", "포투런에 맡기세요"],
    lead: ["PPL 하는 브랜드 찾기부터 제안·협의까지.", "단가는 내가 정해요."],
    hint: "처음이면 바로 가입돼요 · 이용료 없음",
    navStart: "무료로 시작",
    story: {
      summary:
        "예시 화면: 광고주를 탐색하고, 내가 정한 기획 PPL 단가 1,500,000원으로 제안을 받고, 채팅으로 협의하는 흐름",
      list: {
        title: "광고주 탐색",
        badge: "PPL 사례 확인",
        action: "제안하기",
        rows: [
          { initial: "S", tone: "rose", name: "스킨케어 브랜드", detail: "최근 PPL 사례 ↗" },
          { initial: "K", tone: "amber", name: "간편식 브랜드", detail: "PPL 사례 ↗" },
          { initial: "G", tone: "green", name: "게이밍 기어", detail: "최근 PPL 사례 ↗" },
        ],
      },
      offer: {
        label: "내 PPL 단가",
        type: "기획 PPL",
        detail: "1~3분 광고 구간",
        amount: 1500000,
        note: "내가 정한 조건",
      },
      toast: { title: "새 PPL 제안이 도착했어요", detail: "스킨케어 브랜드 · 기획 PPL" },
      chat: {
        initial: "S",
        tone: "rose",
        name: "스킨케어 브랜드",
        them: "제안 잘 봤어요. 촬영 일정 맞춰볼까요?",
        mine: "좋아요, 다음 주 가능해요!",
        status: "협의 중",
      },
    },
    split: {
      title: "귀찮은 영업은 포투런이,\n콘텐츠는 내가.",
      usLabel: "포투런이 해요",
      us: [
        ["search", "PPL 하는 브랜드 찾기", "사람이 확인한 기업과 PPL 사례를 모아 둬요"],
        ["send", "제안 전달", "미가입 브랜드도 포투런이 접수해 연결을 추진해요"],
        ["chat", "협의 한곳에서", "보수·일정을 한 채팅방에서 이어가요"],
      ],
      meLabel: "나는 이것만",
      me: ["단가 정하기", "마음에 드는 제안 고르기", "영상 만들기"],
      note: "보수와 지급 조건은 광고주와 직접 정해요.",
    },
    steps: [
      ["카카오로 가입", "가입과 로그인을 한 번에"],
      ["YouTube 연결", "내 채널 정보를 불러와요"],
      ["단가 등록", "PPL 형식별로 정해요"],
    ],
    stepsNext: "이제 브랜드에 제안하고, 받은 제안에 답하면 돼요",
    faq: [
      ["정말 무료예요?", "네. 인플루언서는 가입부터 제안·협의까지 이용료가 없어요."],
      [
        "수익이 보장되나요?",
        "협업 성사와 수익은 보장되지 않아요. 보수와 지급 조건은 광고주와 직접 정하고, 포투런은 광고비를 보관하거나 정산하지 않아요.",
      ],
      [
        "가입 안 한 브랜드에도 제안할 수 있나요?",
        "네. 포투런이 제안을 접수해 브랜드 연결을 추진해요. 브랜드의 회신이나 협업 여부까지 보장하지는 않아요.",
      ],
      [
        "내 채널 분석이 다 공개되나요?",
        "아니요. 비공개 분석은 내가 고른 광고주·항목·기간에만 제공돼요.",
      ],
      [
        "이메일로 가입한 계정이 있어요",
        <>
          인플루언서 서비스는 카카오 로그인으로 이용해요. 기존 계정은{" "}
          <a href="mailto:leehaksun@porturun.com">계정 이용 문의</a>로 알려 주세요.
        </>,
      ],
    ],
    final: {
      title: "다음 영상엔\nPPL을 넣어 보세요",
      cta: "무료로 시작하기",
      fine: "협업 성사와 수익은 보장되지 않아요 · 보수와 지급은 광고주와 직접 정해요",
    },
  },
  business: {
    badge: "광고주 PPL 섭외",
    title: ["PPL 할 유튜버,", "단가 보고 고르세요"],
    lead: ["인플루언서가 직접 정한 PPL 단가를 비교하고,", "제안부터 협의까지 한곳에서."],
    hint: "처음이면 이메일 인증 후 바로 가입돼요",
    navStart: "시작하기",
    story: {
      summary:
        "예시 화면: 인플루언서를 단가와 함께 탐색하고, 기획 PPL 1,500,000원으로 제안한 뒤 답장을 받아 채팅으로 협의하는 흐름",
      list: {
        title: "인플루언서 탐색",
        badge: "단가 공개",
        action: "제안하기",
        rows: [
          { initial: "자", tone: "amber", name: "자취 요리 채널", detail: "기획 PPL 80만원" },
          { initial: "뷰", tone: "rose", name: "뷰티 루틴 채널", detail: "기획 PPL 120만원" },
          { initial: "테", tone: "lime", name: "테크 리뷰 채널", detail: "기획 PPL 150만원" },
        ],
      },
      offer: {
        label: "보낼 제안",
        type: "기획 PPL",
        detail: "테크 리뷰 채널 · 1~3분",
        amount: 1500000,
        note: "인플루언서가 정한 단가",
      },
      toast: { title: "인플루언서가 답장했어요", detail: "테크 리뷰 채널 · 기획 PPL" },
      chat: {
        initial: "테",
        tone: "lime",
        name: "테크 리뷰 채널",
        them: "제안 감사합니다. 촬영 일정 맞춰볼까요?",
        mine: "좋아요, 제품은 이번 주에 보낼게요",
        status: "협의 중",
      },
    },
    split: {
      title: "단가 문의 메일은 그만,\n조건 보고 제안하세요.",
      usLabel: "포투런이 해요",
      us: [
        ["search", "단가가 보이는 탐색", "인플루언서가 등록한 PPL 형식별 단가를 비교해요"],
        ["chart", "채널 분석 보기", "이용권으로 허용된 채널 분석을 확인해요"],
        ["chat", "제안·협의 한곳에서", "보수·일정을 한 채팅방에서 정리해요"],
      ],
      meLabel: "브랜드는 이것만",
      me: ["예산 정하기", "채널 고르기", "제안 보내기"],
      note: "제작·보수·저작권 계약은 인플루언서와 직접 정해요.",
    },
    steps: [
      ["이메일로 가입", "인증번호로 바로 확인"],
      ["광고주 확인", "기업 정보와 로고 등록"],
      ["탐색·제안", "단가 보고 채널 선택"],
    ],
    stepsNext: "확인이 끝나면 인플루언서를 탐색하고 제안할 수 있어요",
    faq: [
      [
        "비용이 드나요?",
        <>
          가입은 무료예요. 채널 분석 열람과 새 제안에는 채널 이용권(크레딧)이 필요하고, 기존 대화와
          받은 제안의 응답은 무료예요. 금액과 환불 기준은 <a href="/pricing">상품·환불 안내</a>에서
          확인하세요.
        </>,
      ],
      [
        "광고 성과가 보장되나요?",
        "협업 성사와 광고 성과는 보장되지 않아요. 제작·보수·저작권 계약은 인플루언서와 직접 정해요.",
      ],
      [
        "광고주 확인은 왜 필요한가요?",
        "광고주 정보와 로고를 확인한 뒤 인플루언서 탐색을 시작해요. 크레딧 구매에는 사업자·대표자 확인이 필요해요.",
      ],
      [
        "채널 분석은 어디까지 보이나요?",
        "인플루언서가 제공에 동의하고 플랫폼이 허용한 범위만 보여요. 일부 지표는 제공되지 않을 수 있어요.",
      ],
    ],
    final: {
      title: "다음 PPL 채널,\n포투런에서 찾으세요",
      cta: "이메일로 시작하기",
      fine: "협업 성사와 광고 성과는 보장되지 않아요 · 제작·보수 계약은 당사자가 정해요",
    },
  },
};

function Lines({ text }: { text: string }) {
  return text.split("\n").map((line, index) => (
    <Fragment key={line}>
      {index ? <br /> : null}
      {line}
    </Fragment>
  ));
}

export function CreatorLanding({ notice }: { notice?: string }) {
  return <ServiceLanding role="creator" notice={notice} />;
}
export function BusinessLanding({ notice }: { notice?: string }) {
  return <ServiceLanding role="business" notice={notice} />;
}
function ServiceLanding({ role, notice }: { role: Role; notice?: string }) {
  const creator = role === "creator";
  const content = CONTENT[role];
  const alternateUrl = creator ? SURFACE_URLS.advertiser : SURFACE_URLS.influencer;
  return (
    <div className="landing-shell" data-landing="">
      <PostHogSync analyticsId={null} surface={creator ? "influencer" : "advertiser"} role={null} />
      <LandingMotion />
      <header className="landing-header">
        <div className="landing-wrap landing-header-inner">
          <Link href="/" className="landing-brand" aria-label="포투런 홈">
            <Brand variant="combined" tone="reverse" decorative priority />
          </Link>
          <nav aria-label="홈 메뉴" className="landing-header-nav">
            <a href="#start" className="landing-header-link">
              로그인
            </a>
            <a href="#start" className="landing-header-cta">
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
                <HomeAuth
                  notice={notice}
                  fixedRole={role}
                  alternateServiceUrl={alternateUrl}
                  variant="landing"
                />
                <p className="landing-auth-hint">{content.hint}</p>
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
            <p className="landing-steps-next" data-reveal="" style={revealOrder(5)}>
              {content.stepsNext}
              <LandingIcon name="arrow" />
            </p>
          </div>
        </section>

        <section className="landing-section" aria-labelledby="landing-faq-title">
          <div className="landing-wrap landing-faq">
            <div>
              <p className="landing-kicker" data-reveal="">
                자주 묻는 질문
              </p>
              <h2
                id="landing-faq-title"
                className="landing-heading"
                data-reveal=""
                style={revealOrder(1)}
              >
                궁금한 점,
                <br />
                미리 확인하세요
              </h2>
            </div>
            <div className="landing-faq-list" data-reveal="" style={revealOrder(2)}>
              {content.faq.map(([question, answer]) => (
                <details key={question}>
                  <summary>
                    {question}
                    <span className="landing-faq-mark" aria-hidden="true" />
                  </summary>
                  <p>{answer}</p>
                </details>
              ))}
            </div>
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
            <a href="#start" className="landing-cta landing-cta--ink">
              {content.final.cta}
              <LandingIcon name="arrow" />
            </a>
            <p>{content.final.fine}</p>
          </section>
        </div>
      </main>
      <MainFooter
        serviceLink={{
          href: alternateUrl,
          label: creator ? "광고주 서비스를 찾으시나요?" : "인플루언서 서비스로 이동",
        }}
      />
      <div className="landing-sticky" data-landing-sticky="" data-visible="false" inert>
        {creator ? (
          <button type="button" className="button kakao-button" data-landing-kakao="">
            <KakaoSymbol />
            카카오 로그인
          </button>
        ) : (
          <a href="#start" className="landing-cta landing-cta--ink">
            {content.final.cta}
          </a>
        )}
      </div>
    </div>
  );
}
