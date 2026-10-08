import { legalContent } from "@/lib/legal";
import { MainFooter } from "@/components/main-footer";
import { publicPageMetadata } from "@/lib/site";
export const metadata = publicPageMetadata(
  "이용 요금·상품·환불 안내 | 포투런",
  "인플루언서는 무료입니다. 광고주 크레딧은 부가세 포함 1,000원이며 채널 이용권은 168시간입니다. 제공 범위와 환불 조건을 확인하세요.",
  "/pricing",
);
export default function Pricing() {
  return (
    <>
      <main id="main" className="document-page">
        <h1>상품·환불 안내</h1>
        <p>인플루언서는 무료입니다. 사업자·대표자 검증을 마친 광고주가 크레딧을 구매합니다.</p>
        <table>
          <caption>광고주 채널 이용권</caption>
          <tbody>
            <tr>
              <th>충전</th>
              <td>1크레딧 1,000원 · 부가세 포함 · 만료 없음</td>
            </tr>
            <tr>
              <th>이용권</th>
              <td>채널당 1크레딧 · 사용 시점부터 168시간</td>
            </tr>
            <tr>
              <th>제공 범위</th>
              <td>허용된 CPV·타깃 CPV·상세 분석과 새로운 접촉</td>
            </tr>
            <tr>
              <th>다시 선택</th>
              <td>유효한 이용권은 추가 차감·기간 연장 없음</td>
            </tr>
            <tr>
              <th>무료 범위</th>
              <td>기존 대화와 받은 제안의 응답</td>
            </tr>
            <tr>
              <th>일반 환불</th>
              <td>미사용 크레딧 원화 환불 · 이용권 환불 제한은 법적 요건을 충족하는 범위에 적용</td>
            </tr>
          </tbody>
        </table>
        {legalContent.documents.purchase.sections.map((s) => (
          <section key={s.title}>
            <h2>{s.title}</h2>
            {s.paragraphs.map((p) => (
              <p key={p}>{p}</p>
            ))}
          </section>
        ))}
        <h2>데이터와 협업의 한계</h2>
        <p>
          비공개 분석은 소유자의 제공 동의와 플랫폼 허용 범위를 충족한 경우에만 제공됩니다.
          지연·집계 표본·개인정보 보호 제한으로 지표가 제공되지 않을 수 있습니다. 수치는 예상 광고
          성과를 보증하지 않습니다. 광고 보수·계약은 협업 당사자가 별도로 정합니다.
        </p>
        <h2>반환과 고객지원</h2>
        <p>
          미공급·중복결제·상품 설명과 다른 공급 등 법정 반환 사유는 별도 검토합니다. 확인 체크박스가
          법정 반환 권리를 없애지 않습니다. 오래 보유한 크레딧의 PG 취소가 불가능하면 본인·원거래
          확인 후 별도 지급 절차로 처리합니다. 환불·권리 요청·분쟁은{" "}
          <a href="mailto:leehaksun@porturun.com">leehaksun@porturun.com</a>으로 접수할 수 있습니다.
        </p>
        <p>
          <a href="/terms">이용약관</a> · <a href="/privacy">개인정보처리방침</a>
        </p>
      </main>
      <MainFooter />
    </>
  );
}
