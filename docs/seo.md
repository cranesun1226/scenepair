# 검색 노출 관리

## 공개 URL 정책

| URL | 검색 정책 |
| --- | --- |
| 메인·인플루언서 홈 | 검색 허용, 자기 URL을 canonical로 사용 |
| 광고주 홈 | 검색 허용, 광고주 URL을 canonical로 사용 |
| `/pricing`, `/terms`, `/privacy` | 검색 허용, 메인 도메인 문서를 canonical로 사용 |
| 로그인·가입·비밀번호 재설정·결제 반환 | `noindex, nofollow`, 사이트맵 제외 |
| 콘솔·설정·온보딩 | 인증·권한 검사와 `noindex`, 사이트맵 제외 |
| 내부 제품 경로·없는 페이지 | 404, 사이트맵 제외 |

메인 사이트맵에는 홈과 세 공개 문서만, 광고주 사이트맵에는 광고주 홈만 넣는다. 공개 문서의 중복 사본은 수집을 허용해 메인 canonical을 읽게 한다. 로그인·가입도 수집을 허용해 `noindex`를 읽게 한다. robots 차단은 접근 제어와 검색 제외를 대신하지 않는다. 구형 역할 홈이 로그인 화면인 통합 런타임에서는 광고주 랜딩이 활성화된 경우만 광고주 홈을 사이트맵에 넣는다.

홈의 `WebSite`·`Organization` 구조화 데이터는 실제 이름·사이트 URL·로고·공개 운영자 정보만 사용한다. 가상 예시의 채널·단가를 실제 상품·후기·평점으로 마크업하지 않는다. 시행일을 페이지의 수정일로 간주하거나 사이트맵 `lastmod`를 매 요청 시각으로 생성하지 않는다.

이전 인플루언서 도메인의 쿼리 없는 홈·공개 문서는 308로 이동한다. 인증·콘솔·쿼리가 있는 주소는 기존 307과 인증값 제거를 유지한다.

## Google·네이버·Bing 등록과 확인

1. 회사 계정의 기존 등록 상태와 소유권을 확인한다. Google Search Console은 도메인 속성을 사용하면 하위 도메인까지 확인할 수 있다. 네이버 서치어드바이저와 Bing Webmaster Tools에서도 메인·광고주 사이트를 확인한다. HTML 검증 태그가 없다는 이유만으로 미등록으로 단정하지 않는다. DNS·검증 파일 방식도 가능하다.
2. 배포 후 각 사이트의 `/robots.txt`와 `/sitemap.xml`이 200으로 응답하는지 확인한다. 각 검색 도구에 해당 사이트맵을 제출하고, 두 홈과 메인 `/pricing`을 URL 검사·수집 요청한다.
3. 제외 리포트에서 로그인·콘솔이 노출되지 않는지, 공개 페이지가 `noindex`나 robots 차단으로 제외되지 않는지 확인한다. 이미 잘못 노출된 URL은 지속적인 제외 설정과 검색엔진 삭제 도구를 함께 검토한다.
4. 브랜드 검색과 일반 PPL 검색을 나눠 노출·클릭·유효 가입 전환을 본다. 검색 성과와 색인은 보장하지 않으며, 익명 HTTP 검사와 실제 검색봇의 수집 성공을 구분한다.

계정 확인·소유권 검증값·DNS 변경·외부 제출은 실제 접근 권한과 해당 요청 범위에서 진행한다. 검증 토큰을 임의로 만들거나 사이트에 가짜 태그를 넣지 않는다. IndexNow는 참여 검색엔진용 추가 수단이며 Google·네이버 사이트맵 제출을 대신하지 않는다.

소유 확인을 유지하기 위해 `ptr_nextjs/public/navera7790bbcb51aee17d9f6d7a5cdef0cc4.html`의 네이버 공식 확인 파일과 루트 metadata의 Bing `msvalidate.01` 태그를 보존한다. 네이버 파일은 광고주 사이트 등록 화면에서 다운로드했고, Bing 값은 회사 계정의 메인·광고주 등록 화면에서 같은 값임을 확인했다. 이 값은 공개 소유 확인용이며 로그인 자격 증명이 아니다.

## 변경 검증

`ptr_nextjs/tests/seo.test.mjs`는 URL 정책·구조화 데이터 직렬화·이전 도메인 이동 정책을 검사한다. `ptr_nextjs/e2e/seo.spec.ts`는 실제 HTML의 canonical·검색 지시·구조화 데이터, robots·사이트맵과 익명 내부 화면 응답을 검사한다. 통합 런타임과 역할별 앱의 공개 문서 metadata export를 함께 유지한다. 검사 도구·자원 격리는 [개발 안내](development.md#테스트-자원-격리)를 따른다.

공식 기준: [Google 검색 제외](https://developers.google.com/search/docs/crawling-indexing/robots/intro), [Google 사이트명](https://developers.google.com/search/docs/appearance/site-names), [네이버 canonical·로봇 메타](https://searchadvisor.naver.com/guide/markup-structure), [네이버 사이트맵 제출](https://searchadvisor.naver.com/guide/request-feed), [Bing 가이드](https://www.bing.com/webmasters/help/bing-webmaster-guidelines-30fba23a).
