# 자동 PPL 광고주 발굴

기존 업종 키워드·사람 검수 경로와 분리된 opt-in 기능이다. 활성화 이후 예약, 수집, 기업 조사, 실제 로고 확보, 서버 검증, 누적 저장, 조건부 공개, 갱신과 보류 재조사를 worker가 처리한다. 사람 검수 필드와 회원 소유권을 기계 판정으로 채우지 않는다.

## 흐름

1. Django가 worker의 준비 상태와 제공자 목적 승인을 확인하고 24시간마다 작업을 예약한다. 기존 수동 작업과 동시에 실행하지 않는다.
2. YouTube `search.list`: `videoPaidProductPlacement=true`, `order=viewCount`, `relevanceLanguage=ko`. `q`·업종 키워드는 없다. 최초 90일을 하루씩 페이지 끝까지 읽고 완료 이후 최근 7일을 겹쳐 읽는다. 검색 API의 결과 범위이며 전체 YouTube 영상의 완전한 전수 목록을 보장하지 않는다. 한국어 관련성은 국적 필터가 아니다.
3. `videos.list`로 표시·조회수를 재확인한다. 기본 기준 조회수 10,000 이상, 구독자 조건은 없다. 기존 영상은 조건 미달·삭제·표시 제거도 갱신한다.
4. OpenAI Responses API의 고정 모델 `gpt-6-luna`가 제목·설명에서 브랜드, 제품, 관계 유형과 정확한 원문 발췌를 구조화한다. 표시만으로 현금 광고주를 확정하지 않는다. 제품 제공·제휴·불명 관계는 자동 기업 공개에서 제외한다. 자막 다운로드·영상 재생 분석은 포함하지 않는다.
5. 같은 모델의 `web_search`로 공식 홈페이지와 운영 법인을 발견하고 인용 출처의 실제 공식 페이지를 직접 조회해 발췌를 대조한다. 자동 경로는 네이버 검색 API를 사용하지 않는다.
6. 공식 HTML의 로고 파일을 다운로드해 실제 WebP 픽셀로 정규화하고 이미지 입력으로 확인한다. 파일이 없거나 일치하지 않으면 Chromium으로 공식 사이트 로고 요소를 렌더링해 SVG·CSS 로고도 확보한다. robots·DNS·리디렉션 제한을 유지하며 로그인·CAPTCHA는 우회하지 않는다.
7. Django가 발췌·출처·유효기간·실제 로고 파일을 검증한다. 법인 이름과 공식 도메인으로 기업을 연결하고 브랜드별 영상 관계를 누적한다. 기업 상세에 브랜드·제품·채널·게시일이 있는 광고 이력을 게시일순으로 표시한다.

## 공개와 복구

로고 확보와 표시 허락은 별도 조건이다. 공식 원문에 기업 목록 표시 목적의 명시적 로고 사용 근거가 있어야 새 로고를 적용한다. 공개 플래그까지 활성화되면 기존 Django 기업 공개 검증·권한·감사 경로로 공개한다. 미확인·접근 차단·로고 불일치는 비공개 보류하고 재조사한다. 운영자가 숨긴 기업은 다시 공개하지 않는다. 기존 회원 연결·사람 검수값·기존 로고를 보존한다.

결과는 전송 전에 SQLite outbox에 저장한다. 같은 영수증과 지문은 중복 처리하지 않고 변경된 재전송은 거부한다. 부분 완료와 실패 작업은 다음 예약에 체크포인트를 재개한다. 판정 감사에는 모델·기준 버전·상태·영수증을 남긴다. 원문·발췌·조사 사본은 30일 정책으로 정리한다. 만료·삭제·표시 제거된 영상의 자동 근거는 화면에서 제외한다. 기업·영상 관계 식별자는 유지하지만 갱신하지 못한 API 제목·설명을 무기한 표시하지 않는다.

LLM은 UTC 날짜 기준 하루 100회, 검색 tool은 최대 20회다. 검색 요청당 2회분을 미리 예약한다. 입력 크기와 출력 2,000토큰도 제한한다. 호출 상한은 정확한 결제 금액 상한이 아니므로 공급자 프로젝트의 결제 한도도 설정한다. 기존 YouTube 작업 예산도 적용하며 예산 소진은 다음 예약에서 재개한다. 공급자 오류 본문·키·제목을 로그에 남기지 않는다.

## 활성화

기본값은 비활성이다. 개발 검증은 합성 응답과 격리 DB로 수행하며 실제 수집·과금·공개를 실행하지 않는다.

- 서버: `ADVERTISER_RESEARCH_ENABLED=true`, `ADVERTISER_AUTOMATIC_ENABLED=true`, `ADVERTISER_AUTOMATIC_ACTOR_ID=<수집·기업 관리 권한 운영자 ID>`.
- 제공자 목적 승인: 기존 `YOUTUBE_DERIVED_TERMS_ACCEPTED`, `YOUTUBE_ADVERTISER_DERIVATION_APPROVED`, 유효한 목적 범위 승인 기록을 실제로 충족해야 한다. 키 저장이 승인을 대신하지 않는다.
- 수집기: `YOUTUBE_API_KEY`, 후보 등록 토큰, `RESEARCH_OPENAI_API_KEY`, 승인 후 `RESEARCH_LLM_APPROVED=true`. 서비스 DB·관리자 인증정보는 전달하지 않는다.
- SVG·CSS 대체 로고: `RESEARCH_BROWSER=true`와 Chromium 포함 이미지. [수집기 안내](../ptr_django/automation/collector/README.md)를 따른다.
- 자동 공개: `ADVERTISER_AUTOMATIC_PUBLISH_ENABLED=true`. 수집만 켜면 비공개 초안으로 누적한다.
- 조정: `ADVERTISER_AUTOMATIC_LOOKBACK_DAYS`, `ADVERTISER_AUTOMATIC_MIN_VIEWS`, `RESEARCH_LLM_DAILY_CALLS`, `RESEARCH_LLM_DAILY_SEARCH_CALLS`.

자동 수집 플래그를 끄면 진행 작업의 heartbeat·결과 접수도 차단한다. 기존 Admin 수집 작업 화면에서 개별 작업을 중단할 수 있다. 예약·작업·감사는 Django가 소유하며 collector는 내부 API로만 접수한다.
