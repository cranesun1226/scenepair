export function ServiceOverview() {
  return <section className="entry-service wrap" aria-labelledby="entry-service-title">
    <p className="entry-service-kicker">소규모 사업자와 초기 창업자를 위한</p>
    <h2 id="entry-service-title">AI 광고 소재 제작부터 소액 Meta 광고 테스트까지</h2>
    <p className="entry-service-intro">포투런은 공개된 제품 URL을 분석해 광고 방향과 소재를 준비하고, 사용자가 승인한 소재만 소액 광고 테스트로 연결하는 광고 액셀러레이터입니다. 클릭과 제품 방문 반응을 확인해 다음 광고 판단을 돕습니다.</p>
    <div className="entry-service-steps">
      <article><span>01</span><h3>제품 URL 등록</h3><p>SaaS, 앱, 웹 서비스와 디지털 콘텐츠의 공개 URL과 제품 정보를 제출합니다.</p></article>
      <article><span>02</span><h3>AI 소재와 운영 검토</h3><p>AI가 광고 방향과 소재를 만들고, 운영팀과 사용자가 적합성·권리·표현을 확인합니다.</p></article>
      <article><span>03</span><h3>작은 예산으로 반응 확인</h3><p>승인 소재의 Meta 광고 반응을 방문 중심으로 측정하고 개선 또는 다음 단계를 판단합니다.</p></article>
    </div>
    <dl className="entry-service-facts">
      <div><dt>누구를 위한 서비스인가요?</dt><dd>공개된 제품 URL이 있는 소규모 사업자, 초기 창업자와 1인 사업자를 위한 서비스입니다.</dd></div>
      <div><dt>어떤 제품을 지원하나요?</dt><dd>SaaS, 앱, 웹 서비스와 디지털 콘텐츠를 우선 지원합니다.</dd></div>
      <div><dt>무엇을 확인할 수 있나요?</dt><dd>Meta 노출·클릭과 서버에서 확인한 제품 방문, 광고비와 방문 효율을 확인합니다. 매출을 보장하지는 않습니다.</dd></div>
    </dl>
    <aside className="entry-service-note"><strong>정확히 알려드려요.</strong><span>포투런은 AI 투자, 자동매매 또는 금융 백테스트 플랫폼이 아닙니다. 광고 소재와 시장 반응을 검증하는 서비스입니다.</span></aside>
  </section>;
}
