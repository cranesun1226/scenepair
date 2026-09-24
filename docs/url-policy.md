# 콘솔 URL 정책

단일 `/` 위에서 탭·선택 상태를 쿼리 파라미터로 관리한다. 이 문서는
파라미터 소유권과 히스토리(push/replace) 규칙을 고정한다.

## 파라미터 분류

- 선택(selection): 특정 엔티티를 가리킨다. 탭을 벗어나면 삭제한다.
- 선호(preference): 보기 방식이다. 탭을 옮겨도 유지하고 복귀 시 복원한다.

| 파라미터 | 분류 | 소유 탭 | 값 형식 |
|---|---|---|---|
| `tab` | 내비게이션 | 전체 | 역할별 탭 키 |
| `companyTab` | 선호 | 광고주 `company` | `info` \| `requests` |
| `channelTab` | 채널 화면 | 인플루언서 `channel` | 기본 `overview`(성과), `audience`(시청자), `profile`(협업 설정). 기존 링크 `videos`는 성과의 공개 영상 목록, `manage`는 채널 관리로 복원 |
| `thread` | 선택 | 양쪽 `workspace` | `offer:<uuid>` |
| `request` | 선택 | 광고주 `company` | `<uuid>` |
| `opportunity` | 이전 링크 호환 | 인플루언서 `market` | `campaign:<uuid>` \| `company:<id>`를 광고주 목록의 강조 행으로 복원한 뒤 삭제 |
| `creator` | 이전 링크 호환 | 광고주 `creators` | `<channelUuid>:<pplType>`을 채널 목록의 강조 행으로 복원한 뒤 삭제 |
| `q`·`ppl`·`min`·`max`·`sort`·`hide`·`page` | 선호 | 인플루언서 `market` | 검색어·PPL 다중·금액·정렬·진행중제외·1-based 페이지 |
| `q`·`ppl`·`min`·`max`·`sort`·`hide`·`page`·`campaign` | 선호 | 광고주 `creators` | 검색어·PPL 다중·보수·정렬·진행중제외·1-based 페이지·제안 캠페인 |
| `channel`·`period` | 선호 | 인플루언서 `channel` | 선택 채널·분석 기간(28·90·365, 기본 28) |
| `notice` | 일회성 | 전체 | 소비 후 즉시 삭제 |
| `select` | 일회성 | 메인 | 존재하면 역할 자동 이동을 건너뛰고 선택 화면 표시 |

소유권은 `CONSOLE_NAV`·`TAB_SELECTION_PARAMS`(`ptr_nextjs/src/lib/console-nav.ts`)가
유일한 기준이다. 새 선택 파라미터를 추가하면 소유 탭도 함께 등록한다.
`select`는 콘솔 탭이 아니라 메인 라우터가 소유한다.

## 메인 스탬프

`GET /stamp?role=creator|business&action=set|remove&next=<절대 URL>`은 메인
진입점 전용이다. 다른 진입점에서는 404를 반환한다. `next`의 URL origin이
인플루언서 또는 광고주 콘솔 origin과 정확히 일치할 때만 허용하고, 아니면
메인 `/`로 돌려보낸다. 역할 힌트 쿠키(`porturun_roles`)에는 두 역할 중 하나
또는 둘 다를 `+`로 연결해 기록한다. 만료·손상된 힌트는 자동 이동을 유발하지
않는다. 쿠키는 힌트이므로 최종 판정은 각 콘솔 세션이 한다. 주소에 토큰·이메일·비밀번호를 싣지 않는다. 단, 비밀번호 재설정 링크(`/reset-password?uid&token`)는 예외이며 해당 페이지는
저장·색인하지 않는다.

## 히스토리 규칙

- 탭·서브탭 전환: `pushState`. 뒤로가기는 이전 탭으로 돌아간다.
- 다른 영역에서 사이드바 `채널`을 선택하면 `overview`로 진입한다. 목적이 있는 협업 설정·채널 관리 링크와 브라우저 뒤로가기는 URL의 화면을 유지한다. 채널 안에서 탭을 바꿀 때 현재 스크롤을 강제로 최상단으로 옮기지 않는다.
- 탐색 필터 변경: `replaceState`. 페이지 단독 이동: `pushState`로 뒤로가기에
  남긴다. 필터·페이지는 선호라 탭을 옮겨도 유지하고 복귀 시 복원한다.
- 채팅방 첫 선택: `pushState`. 채팅방 갈아타기: `replaceState`.
  좌측 패널의 채팅 선택도 같은 규칙을 따른다. 다른 탭에서
  선택하면 탭 이동·선택 설정을 한 번에 조합해 단일 `push`로
  이동하고, 채팅 탭 안에서 방을 갈아타면 `replaceState`로
  바꾼다.
- 채팅방 닫기·목록 복귀 버튼: 진입 때 push했으면 `history.back()`, 직접 URL 진입이면
  `replaceState`로 목록 URL을 만든다. 버튼과 브라우저 뒤로가기가 같은 결과를 낸다.
- 선택 파라미터 정리·정규화(첫 의뢰 자동 선택 등): `replaceState`로만 수행한다.
  히스토리 항목을 늘리지 않는다.
- 알림·작성 완료 같은 프로그래밍 이동: URL을 한 번에 조합해 **단일 push**로
  이동한다. 선택 설정과 탭 이동을 나누어 push하지 않는다.

## 탭 전환 시 정리

사용자가 좌측 패널의 기능 목록·아바타 메뉴로 탭을 옮기면 이동 대상
탭이 소유하지 않은 선택 파라미터를 삭제한다. 설정은 아바타 메뉴로
진입하며 같은 `pushState` 규칙을 따른다. 같은 탭 안의 이동, 알림 이동,
초기 로드에는 적용하지 않는다. 정리 결과는 `?tab` 설정과 같은
`pushState` 한 번에 담는다.

- 예: `?tab=workspace&thread=offer:…`에서 탐색 클릭 →
  `?tab=market` (`thread` 삭제).
- 뒤로가기로 돌아오면 이전 히스토리 항목의 URL 그대로 복원된다.
  앞으로 이동(새 클릭)은 깨끗한 목록에서 시작한다.

## 이전 탐색 링크와 상세 복원

탐색에는 별도 상세 화면이 없다. 이전 `opportunity`·`creator` 링크는 기존 상세 API로
대상을 찾고 현재 목록에 없더라도 강조 카드를 목록 위에 표시한 뒤 선택 파라미터를
`replaceState`로 제거한다. 없는 대상이나 권한 없는 값은 안내를 표시한다.
`thread`·`request`는 현재 목록에 없어도 상세 API로 조회해 복원한다.

## 목록 페이징 계약

- 오프셋 목록(탐색): `limit`(기본 20, 최대 50)·`offset`, 응답은
  광고주 `{companies, total, limit, offset}`, 채널 `{creators, total, limit, offset}`이다.
  광고주의 공개 캠페인 전체는 별도 페이지 목록 `{campaigns, total, limit, offset}`으로
  같은 카드에서 펼친다. 정렬은 안정적인 PK 타이브레이커를 포함한다.
- 커서 목록(채팅 메시지, 상담 메시지, 알림): `before`(배타적 상한)·`after`(배타적
  하한), 응답은 `{messages|notifications, has_more}`. 빈 결과는 빈 배열 +
  `has_more: false`로 응답한다.
- 무효 커서는 400으로 응답한다(상담·알림). 채팅방의 조용한 0 취급은 기존
  클라이언트와의 하위호환을 위해 유지하는 레거시이며 신규 목록에는 적용하지
  않는다.
- 잘라내기 상수(`[:100]` 등)로 응답을 끝내지 않는다. 더 볼 수 있으면
  `has_more: true`와 이어지는 커서를 제공한다.

## 관측

URL 쿼리는 Sentry·PostHog 전송 전에 제거된다. 선택 파라미터에 식별자 외의
정보(검색어·메모·금액)를 싣지 않는다. 공유용 파라미터를 늘릴 때는 제거 규칙
예외가 필요한지 [PostHog 설계](posthog.md)·[Sentry](sentry.md)와 함께 검토한다.
