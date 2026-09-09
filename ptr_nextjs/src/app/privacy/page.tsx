import Link from "next/link";
import type { Metadata } from "next";

export const metadata: Metadata = { title: "개인정보 안내" };

export default function PrivacyPage() {
  return <main id="main" className="wrap legal-page"><h1 className="page-title">개인정보 안내</h1><p className="page-intro">제품 추천과 접수 확인에 필요한 정보를 기록해요.</p>
    <h2>제품을 제출할 때</h2><p>제품 주소와 제출 시각을 저장해요. 이름이나 이메일은 요청하지 않아요. 비공개 확인 링크를 가진 사람은 접수 상태와 운영팀 안내를 볼 수 있어요. 제품 주소에 개인정보나 비밀 토큰을 넣지 마세요.</p>
    <h2>제품을 찾을 때</h2><p>선택한 역할과 필요한 일, 제품 소개를 통한 방문·질문 완료·제품 이동 시각을 기록해요. 제품 추천과 성장 실험의 효과를 확인하는 데 사용해요. 기록은 방문 단위이며, 서로 다른 방문을 같은 사람의 기록으로 연결하지 않아요.</p>
    <h2>외부 제품으로 이동할 때</h2><p>제품 주소에 포투런의 유입 경로 식별자를 붙여요. 선택한 답변과 비공개 확인 링크는 전달하지 않아요. 이동한 서비스에는 해당 서비스의 개인정보 처리방침이 적용돼요.</p>
    <h2>정보 보관</h2><p>수집 정보는 권한이 있는 운영자가 확인해요. 익명 방문 기록은 90일이 지나면 운영자가 삭제 작업을 진행해요. 제품 정보는 등록 유지와 검토에 사용하고, 불필요해지면 삭제해요. 자동 분석, 광고 픽셀, 결제 정보 수집은 사용하지 않아요.</p>
    <Link className="text-link" href="/">처음으로</Link>
  </main>;
}
