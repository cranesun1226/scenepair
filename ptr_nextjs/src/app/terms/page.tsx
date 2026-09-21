import type { Metadata } from "next";
import { publicPageMetadata } from "@/lib/site";
import { currentSurface } from "@/lib/surface";

export async function generateMetadata(): Promise<Metadata> {
  if (await currentSurface() !== "main") return { robots: { index: false, follow: false } };
  return publicPageMetadata("이용 안내 | 포투런", "포투런의 계정, 채널 분석, 기업 인증 및 광고 협업 이용 안내를 확인하세요.", "/terms");
}

export default function Terms() {
  return <main id="main" className="document-page"><h1>이용 안내</h1><p>Porturun의 유튜버 서비스는 본인이 접근 권한을 가진 YouTube 채널을 연결하고 성과·시청자를 확인하는 초기 분석 서비스입니다.</p>
    <h2>계정과 연락처</h2><p>카카오 계정 하나로 가입·로그인합니다. 가입 후 인플루언서는 YouTube 채널 연결을, 광고주는 기업 상담 신청을 진행합니다. 서비스 진행 연락은 카카오 계정이 제공한 이메일·전화번호와 서비스 내 알림으로 이루어지며, 이메일 알림은 설정에서 선택할 수 있습니다. 연락처는 광고성 안내에 사용하지 않습니다.</p>
    <h2>연결과 데이터</h2><p>연결하려는 Google 계정과 채널의 접근 권한을 확인해 주세요. 공개 누적 통계와 기간별 인증 통계는 집계 범위가 다릅니다. YouTube의 데이터 지연·개인정보 보호 제한·API 오류로 일부 값이 제공되지 않을 수 있습니다.</p>
    <h2>분석의 한계</h2><p>표시되는 통계는 광고 수익, 미래 조회수 또는 광고 거래 성사를 보장하지 않습니다. 쇼츠·라이브·일반 영상은 형식에 따라 성과의 의미가 다르며, 동일한 간접 광고 기준으로 비교하지 않습니다.</p>
    <h2>기업 승인과 매칭</h2><p>제출된 기업 정보와 담당자 연락처를 운영진이 직접 확인한 뒤 승인합니다. 승인 배지는 운영 확인이 끝났음을 표시하며, 담당자의 모든 권한·기업 신용·지급 능력·거래 이행을 보증하지 않습니다. 본인이 의뢰할 권한이 있는 기업·브랜드의 정확한 정보를 등록해 주세요. 심사 후 결과 또는 보완 요청을 안내합니다.</p>
    <p>포투런은 실제 예산과 일정이 있는 캠페인을 검토하고 비공개로 참여 의향을 확인합니다. 매칭 성사나 성과를 보장하지 않으며, 후보 확보가 어려우면 조건 변경이나 종료를 안내할 수 있습니다. 운영팀이 제안과 협의를 중개하고, 기업·유튜버가 동일한 최종 조건 버전을 승인하면 조건이 확정됩니다.</p>
    <h2>파일럿 비용과 거래</h2><p>초기 파일럿의 포투런 이용료는 무료입니다. 유튜버의 광고 보수와 제품 제공·촬영 등 비용은 별도입니다. 계약과 광고 보수 지급은 당사자 간 외부 절차로 진행하며 포투런은 결제·예치·정산을 제공하지 않습니다. 최종 조건 승인 기록은 별도 계약서를 대체하지 않습니다. 완료 여부는 운영팀이 확인해 기록합니다.</p>
    <p>YouTube 채널 연결과 분석 서비스를 이용하면 <a href="https://www.youtube.com/t/terms" target="_blank" rel="noreferrer">YouTube 이용약관</a>에도 동의하게 됩니다. 데이터 처리와 연결 해제는 <a href="/privacy">개인정보 처리 안내</a>에서 확인할 수 있습니다.</p><a className="button quiet" href="/">돌아가기</a>
  </main>;
}
