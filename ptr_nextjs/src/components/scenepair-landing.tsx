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

const REVIEW_PATH = scenePairPath("creator", "/console/review");

function ReviewHome() {
  return (
    <>
      <main id="main" className="scenepair-main">
        <div className="scenepair-copy">
          <p className="scenepair-kicker">공개 베타 · AI 영상 검수</p>
          <h1>
            {"캠페인 가이드와\n광고 규제를\n"}
            <em>조항 단위로.</em>
          </h1>
          <p className="scenepair-lead">
            영상의 어느 시각, 어떤 장면이 근거인지까지 짚어 드려요. 고칠 곳은 편집툴 마커로 바로
            넘깁니다.
          </p>
          <ul className="scenepair-chips" aria-label="주요 기능">
            <li>조항별 근거·시각</li>
            <li>편집툴 마커</li>
            <li>7일 후 자동 삭제</li>
          </ul>
        </div>
        <Link className="scenepair-upload" href={`${REVIEW_PATH}?review=new`}>
          <strong>새 검수 시작</strong>
          <span className="scenepair-drop">
            <span aria-hidden="true">문</span>
            <span>
              <b>캠페인 가이드</b>
              <small>PDF·DOCX·TXT, 10MB까지</small>
            </span>
          </span>
          <span className="scenepair-drop">
            <span aria-hidden="true">▶</span>
            <span>
              <b>전체 편집본 영상</b>
              <small>MP4·MOV·WebM, 30분·200MB까지</small>
            </span>
          </span>
          <span className="scenepair-button">검수 시작</span>
          <small className="scenepair-fine">로그인 없이 하루 3건</small>
        </Link>
      </main>
      <section className="scenepair-steps" aria-label="이용 순서">
        <div>
          <span>1</span>
          <h2>가이드·영상 올리기</h2>
          <p>가이드 문서에서 확인할 조항을 원문 그대로 뽑아요.</p>
        </div>
        <div>
          <span>2</span>
          <h2>광고 구간 확인</h2>
          <p>AI가 찾은 광고 구간을 직접 확인하고 확정해요.</p>
        </div>
        <div>
          <span>3</span>
          <h2>조항별 결과·마커</h2>
          <p>조항마다 판정과 근거 장면, 수정 제안을 보고 편집툴로 내보내요.</p>
        </div>
      </section>
      <p className="scenepair-disclaimer">
        검토 보조 자료이며 법적 적합성이나 게시 승인을 뜻하지 않아요. 담당자 확인이 필요해요.
      </p>
    </>
  );
}

export function ScenePairLanding({ role }: { role: "main" | "creator" | "advertiser" }) {
  const copy = role === "advertiser" ? advertiser : creator;
  return (
    <div className="scenepair-landing">
      <header className="scenepair-header">
        <Link href="/" className="scenepair-wordmark" aria-label="씬페어 홈">
          씬페어 <span>ScenePair</span>
        </Link>
        <nav aria-label="주 메뉴">
          <Link href="/" aria-current={role === "main" ? "page" : undefined}>
            영상 검수
          </Link>
          <Link href={REVIEW_PATH}>검수 목록</Link>
        </nav>
      </header>
      {role === "main" ? (
        <ReviewHome />
      ) : (
        <main id="main" className="scenepair-main">
          <div className="scenepair-copy">
            <p className="scenepair-kicker">
              공개 베타 · {role === "advertiser" ? "광고주" : "인플루언서"}
            </p>
            <h1>{copy.heading}</h1>
            <p className="scenepair-lead">{copy.lead}</p>
            <Link
              className="scenepair-button"
              href={scenePairPath(role, role === "advertiser" ? "/console" : "/console/discover")}
            >
              {copy.action} <span aria-hidden="true">↗</span>
            </Link>
            <p className="scenepair-note">
              로그인 없이 둘러볼 수 있어요. 계정과 협업 제안 기능은 준비 중입니다.
            </p>
          </div>
          <div className="scenepair-illustration" aria-hidden="true">
            <span />
            <span />
          </div>
        </main>
      )}
      <MainFooter />
    </div>
  );
}
