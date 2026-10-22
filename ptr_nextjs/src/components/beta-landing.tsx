import Link from "next/link";
import { Brand } from "./brand";
import { MainFooter } from "./main-footer";
import { BetaInterest } from "./beta-interest";
import "@/app/beta.css";

export function BetaLanding() {
  return (
    <div className="beta-landing">
      <header className="beta-landing-header">
        <Link href="/" aria-label="포투런 홈">
          <Brand variant="wordmark" decorative priority />
        </Link>
        <nav aria-label="홈 메뉴">
          <a href="#notify">출시 알림</a>
          <a className="button primary" href="/console">
            둘러보기 <span aria-hidden="true">↗</span>
          </a>
        </nav>
      </header>
      <main id="main">
        <section className="beta-hero" aria-labelledby="beta-title">
          <span className="beta-badge">PUBLIC BETA · 공개 베타</span>
          <h1 id="beta-title">
            PPL을 하는 브랜드,
            <br />
            <span>먼저 둘러보세요.</span>
          </h1>
          <p>
            영상 속 광고주와 PPL 사례를 한곳에서.
            <br />
            로그인 없이 살펴보고, 다음 협업의 가능성을 찾아보세요.
          </p>
          <a className="button primary beta-browse" href="/console">
            로그인 없이 둘러보기 <span aria-hidden="true">→</span>
          </a>
          <p className="beta-hero-note">
            포투런은 지금 베타 버전으로 개발 중이에요.
            <br />
            채팅·제안·채널 연결은 준비를 마친 뒤 열립니다.
          </p>
        </section>
        <section className="beta-availability" aria-label="베타에서 이용할 수 있는 기능">
          <article>
            <span className="beta-availability-label">지금 둘러볼 수 있어요</span>
            <h2>광고주와 PPL 사례 탐색</h2>
            <p>공개된 광고 영상, 분야별 흐름, 광고주 상세와 광고 이력을 확인하세요.</p>
            <a href="/console/discover">
              광고주 탐색하기 <span aria-hidden="true">→</span>
            </a>
          </article>
          <article>
            <span className="beta-availability-label beta-availability-label--pending">
              준비 중
            </span>
            <h2>계정을 연결하는 협업 기능</h2>
            <p>로그인·회원가입, 채팅·제안, YouTube 채널 연결과 영상 검수는 준비 중이에요.</p>
            <a href="#notify">
              준비되면 이메일로 알려드릴게요 <span aria-hidden="true">↓</span>
            </a>
          </article>
        </section>
        <section className="beta-notify-section" id="notify" aria-labelledby="beta-notify-title">
          <div>
            <span className="beta-eyebrow">다음 소식 함께 받아요</span>
            <h2 id="beta-notify-title">준비되면 알려드릴게요.</h2>
            <p>
              서비스 출시와 기능 오픈 소식을 이메일로 받아보세요.
              <br />
              계정을 만들지 않아도 신청할 수 있어요.
            </p>
          </div>
          <BetaInterest />
        </section>
      </main>
      <MainFooter />
    </div>
  );
}
