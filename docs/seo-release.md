# 포투런 검색 노출 갱신

## 목적

검색엔진과 검색형 LLM이 포투런을 이전 금융 백테스트 서비스가 아니라 현재의 **소액 광고 액셀러레이터**로 이해하도록 공개 정보를 일치시킨다.

## 배포 후 확인

다음 주소가 모두 `200`이고 운영 도메인을 가리키는지 확인한다.

- `/`: 한국어 홈, canonical과 `ko-KR`/`en-US` alternate, `Organization`·`WebSite`·`Service` JSON-LD
- `/en`: 영어 서비스 소개와 영어 canonical
- `/robots.txt`: 공개 페이지 허용, 인증·관리·API 경로 차단, sitemap 선언
- `/sitemap.xml`: 한국어 홈과 영어 소개를 포함한 공개 URL
- `/llms.txt`: 현재 서비스 정의와 이전 금융 서비스가 아니라는 명시

## 재수집 요청

1. Google Search Console에서 `https://www.porturun.com/`의 URL 검사를 실행하고 색인 생성을 요청한 뒤 `/sitemap.xml`을 제출한다.
2. 네이버 서치어드바이저에서 사이트 소유를 확인하고 `/sitemap.xml`을 제출한 뒤 홈과 `/en` 수집을 요청한다.
3. Bing Webmaster Tools를 사용한다면 같은 sitemap을 제출한다.
4. 각 도구에서 canonical, robots, 구조화 데이터 오류와 실제 수집 시점을 확인한다.

검색 결과 문구는 검색엔진이 쿼리별로 다시 만들 수 있고 재수집에는 시간이 걸린다. 코드 배포만으로 기존 문구가 즉시 교체되거나 특정 순위가 보장되지는 않는다.
