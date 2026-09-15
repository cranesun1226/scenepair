export default function Privacy() {
  return <main id="main" className="document-page"><h1>개인정보 처리 안내</h1>
    <p>Porturun은 Google 인증으로 계정을 식별하고, 사용자가 승인한 YouTube 채널을 분석하기 위해 데이터를 처리합니다. 현재 인증 통계는 본인에게만 제공하며 광고주나 다른 사용자에게 공유하지 않습니다.</p>
    <h2>처리하는 정보와 목적</h2><p>Google 계정의 고유 식별자와 표시 이름을 가입·로그인에 사용합니다. 이메일 인증 여부는 로그인 검증에만 사용하고 이메일 주소는 저장하지 않습니다. YouTube 채널 정보, 공개 영상 통계, 승인한 채널의 조회·시청시간·시청자 통계는 대시보드 분석에 사용합니다.</p>
    <h2>접근 권한과 보관</h2><p>Google 기본 인증과 YouTube 채널·시청 통계의 읽기 전용 권한을 요청합니다. 자동 수집에 필요한 연결 정보는 서버에 암호화해 저장하며, 브라우저에 제공하지 않습니다. 분석 데이터는 30일 이내 갱신하거나 삭제합니다. Google 인증과 YouTube 데이터 수집에 Google 서비스를 이용합니다.</p>
    <h2>연결 해제와 삭제</h2><p>대시보드의 연결 설정에서 채널 연결을 해제하거나 저장 데이터를 삭제할 수 있습니다. 로컬 데이터와 수집 작업은 즉시 삭제·중단하고, 마지막 채널의 Google 승인 철회는 서버에서 처리하며 실패 시 재시도합니다. 같은 Google 계정의 다른 채널은 재연결이 필요할 수 있습니다. YouTube 원본 영상이나 채널은 삭제하지 않습니다.</p>
    <p>Google에서도 <a href="https://myaccount.google.com/permissions" target="_blank" rel="noreferrer">앱 접근 권한을 철회</a>할 수 있습니다. <a href="https://policies.google.com/privacy" target="_blank" rel="noreferrer">Google 개인정보처리방침</a>도 확인해 주세요.</p>
    <p className="small-muted">현재 초기 서비스의 개인정보 처리 안내입니다. 공개 출시 전 운영자 정보와 개인정보 문의 창구를 포함한 정식 개인정보처리방침을 확정합니다.</p><a href="/">돌아가기</a>
  </main>;
}
