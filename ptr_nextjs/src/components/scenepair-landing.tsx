import Link from "next/link";
import { scenePairPath } from "@/lib/scenepair-routes";
import { MainFooter } from "./main-footer";
import "@/app/scenepair.css";

const creator = {
  heading: "내 채널과 어울리는\n브랜드를 찾아보세요.",
  lead: "영상 속 PPL 사례와 광고주별 협업 이력을 한곳에서 둘러볼 수 있어요.",
  action: "광고주 탐색하기",
};
const advertiser = {
  heading: "다음 캠페인에 어울리는\nPPL을 발견하세요.",
  lead: "영상과 광고주 사례를 둘러보고, 다른 브랜드가 어떤 콘텐츠와 협업했는지 살펴보세요.",
  action: "PPL 사례 둘러보기",
};

export function ScenePairLanding({ role }: { role: "main" | "creator" | "advertiser" }) {
  const copy = role === "advertiser" ? advertiser : creator;
  return (
    <div className="scenepair-landing">
      <header className="scenepair-header">
        <Link href="/" className="scenepair-wordmark" aria-label="씬페어 홈">
          씬페어 <span>ScenePair</span>
        </Link>
        <nav aria-label="역할 선택">
          <Link href="/advertiser" aria-current={role === "advertiser" ? "page" : undefined}>
            광고주
          </Link>
          <Link href="/influencer" aria-current={role === "creator" ? "page" : undefined}>
            인플루언서
          </Link>
        </nav>
      </header>
      <main id="main" className="scenepair-main">
        <div className="scenepair-copy">
          <p className="scenepair-kicker">
            공개 베타{role !== "main" && (role === "advertiser" ? " · 광고주" : " · 인플루언서")}
          </p>
          <h1>{role === "main" ? "함께 만드는\n다음 장면." : copy.heading}</h1>
          <p className="scenepair-lead">
            {role === "main"
              ? "PPL 사례를 살펴보고, 브랜드와 크리에이터가 함께할 기회를 발견하세요."
              : copy.lead}
          </p>
          {role === "main" ? (
            <div className="scenepair-actions">
              <Link className="scenepair-button" href="/advertiser">
                광고주로 둘러보기 <span aria-hidden="true">↗</span>
              </Link>
              <Link className="scenepair-button alternate" href="/influencer">
                인플루언서로 둘러보기 <span aria-hidden="true">↗</span>
              </Link>
            </div>
          ) : (
            <>
              <Link
                className="scenepair-button"
                href={scenePairPath(role, role === "advertiser" ? "/console" : "/console/discover")}
              >
                {copy.action} <span aria-hidden="true">↗</span>
              </Link>
              <p className="scenepair-note">
                로그인 없이 둘러볼 수 있어요. 계정과 협업 제안 기능은 준비 중입니다.
              </p>
            </>
          )}
        </div>
        <div className="scenepair-illustration" aria-hidden="true">
          <span />
          <span />
        </div>
      </main>
      <MainFooter />
    </div>
  );
}
