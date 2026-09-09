# 광고주 카카오 단일 로그인·가입 서비스 구현 명세

- 작성일: 2026-09-09
- 대상: Porturun(포투런)의 광고주 웹 계정, Next.js 16 + Django 5.2/DRF + PostgreSQL
- 상태: 구현용 설계안. 이 문서의 기본값으로 구현하며, 출시 전 확인 항목은 §17에 별도 명시한다.
- 범위: 화면·문구·가입·인증·권한·제품 귀속·기존 데이터 이전·로그아웃·연결 해제·탈퇴·운영·검증.
- 용어: **카카오 인증 성공**은 본인 카카오 계정을 확인한 상태, **가입 완료**는 포투런 필수 동의와 표시 이름 저장을 마친 상태, **광고 집행**은 운영자가 승인한 제품의 성장 실험을 실제 매체에서 운영하는 행위다. 세 사건을 구별한다.

## 1. 제품 결정과 범위

### 1.1 반드시 지킬 결정

1. 광고주의 신규 가입과 재로그인은 **카카오 한 가지 수단**만 제공한다. 이메일·비밀번호·다른 소셜 로그인·비회원 신규 제출은 제공하지 않는다.
2. 로그인과 회원가입 버튼을 나누지 않고 **「카카오로 시작하기」** 하나로 진입한다. 서버가 기존 계정 여부를 판단한다.
3. 1인 창업자, 예비 창업자, 개인 광고주도 가입할 수 있다. 가입 시 사업자등록번호, 회사명, 전화번호, 결제수단을 요구하지 않는다.
4. 신규 가입의 서비스 입력은 **표시 이름 1개 + 필수 동의 2개**다. 카카오 이메일·닉네임·프로필 이미지·전화번호 동의항목은 요청하지 않는다. 이메일이 없는 카카오 계정도 정상 가입된다.
5. 로그인한 개인(User), 광고주 작업 공간(AdvertiserAccount), 등록 제품(Product)을 분리한다. MVP에서는 개인 1명당 작업 공간 1개, 소유자 1명이며 제품은 여러 개 등록 가능하다.
6. 가입 완료 후 바로 제품을 제출할 수 있다. 가입이나 제품 제출로 광고비가 청구되거나 광고가 자동 집행되지 않는다.
7. 제품 발견(`/find`)과 추천·이동은 계속 비회원에게 공개한다. 광고주 계정과 익명 Visit을 자동 결합하지 않는다.
8. Django 관리자 계정은 운영자 전용 별도 경로다. 기존 `/admin/` 비밀번호 인증을 유지하되 일반 광고주에게 노출하거나 가입 우회 경로로 사용하지 않는다.
9. 이메일, 제품 URL, 표시 이름이 같다는 이유로 계정이나 제품 소유권을 자동 병합하지 않는다. 카카오의 앱 단위 회원번호로만 인증 계정을 식별한다.
10. 계정 공유·소유권 자동 이전·카카오 계정 교체·팀 초대·회원용 비밀번호 복구는 MVP에서 제공하지 않는다.

### 1.2 현재 코드에서 바뀌는 점

| 현재 근거 | 현재 동작 | 목표 동작 |
| --- | --- | --- |
| `ptr_nextjs/src/components/submit-form.tsx` | 비회원 URL 제출 후 `/s/{token}` | URL 임시 보관 → 카카오 로그인/가입 → 제출 확인 → 계정 귀속 제품 생성 |
| `ptr_django/growth/views.py::submit` | 호출자 구분 없이 Product 생성 | ACTIVE 광고주만 생성, 소유자는 서버가 설정 |
| `growth/models.py::Product` | 소유자 없음, receipt_token 필수 | advertiser FK와 접수 링크 활성 여부 추가 |
| `growth/views.py::receipt` | 토큰 소지만으로 조회 | 기존 미귀속 제품만 한시적 유지, 계정 귀속 시 즉시 폐기 |
| `config/settings.py::REST_FRAMEWORK` | 인증 클래스 없음, AllowAny | 공개 API를 명시하고 광고주 API에 세션 인증·권한 검사 추가 |
| `ptr_nextjs/src/lib/api.ts` | POST/GET 및 공통 오류만 지원 | CSRF·PATCH·DELETE·204·구조화 오류·세션 만료 처리 |
| `ptr_nextjs/next.config.ts` | 동일 출처 `/api/`를 Django로 rewrite | 구조 유지, 인증 쿠키·리다이렉트·캐시 동작 검증 |
| `/privacy`, README | 이름·이메일을 요청하지 않음, 비회원 제출 안내 | 계정 데이터 처리와 카카오 가입 안내로 개정 |

현재 README대로 결제·자동 광고 집행·메일 발송은 존재하지 않는다. 본 기능에서 존재하지 않는 결제, 사업자 인증, 광고 매체 연동을 완료한 것처럼 표시하지 않는다.

## 2. 사용자 여정과 상태 모델

```mermaid
flowchart TD
    A[랜딩: URL 입력 또는 광고주 시작] --> B[카카오로 시작하기]
    B --> C[카카오 인증 및 제공 동의]
    C -->|취소/오류| B
    C --> D{서버 계정 상태 판정}
    D -->|신규 또는 가입 미완료| E[표시 이름·필수 동의]
    E --> F[가입 완료: ACTIVE]
    D -->|기존 ACTIVE| G{필수 동의 최신?}
    G -->|아니오| H[변경 약관 동의]
    H --> I[원래 목적지 복귀]
    G -->|예| I
    F --> I
    I -->|URL 초안 있음| J[제품 제출 내용 확인]
    I -->|초안 없음| K[내 광고: 제품 목록]
    J --> L[제출: 소유권 포함 저장]
    L --> M[접수 완료·검토 대기]
    D -->|이용 정지| N[정지 안내·문의]
    D -->|연결 해제| O[재연결 안내 및 확인]
    O --> G
    D -->|탈퇴 처리 중| P[탈퇴 처리 안내]
```

### 2.1 계정 상태

`AccountProfile.status`를 서버의 단일 기준으로 사용한다. 브라우저 저장 값이나 카카오 토큰 존재 여부로 권한을 결정하지 않는다.

| 상태 | 생성/전이 조건 | 허용 | 금지/다음 상태 |
| --- | --- | --- | --- |
| `PENDING_SIGNUP` | 최초 카카오 인증 후 내부 User·Identity 생성 | 가입 정보 조회/완료, 로그아웃, 가입 취소 | 제품 API 금지. 완료하면 ACTIVE |
| `ACTIVE` | 가입 트랜잭션 완료 | 본인 작업 공간 조회, 제출, 설정, 탈퇴 | 약관 미동의 시 업무 API 제한 |
| `SUSPENDED` | 운영자가 사유와 함께 이용 정지 | 제한 안내·문의·탈퇴 신청 | 제품 작성·일반 로그인 세션 금지. 운영자만 해제 |
| `REAUTH_REQUIRED` | 외부 카카오 연결 해제 | 카카오 재인증 후 재연결 확인, 탈퇴 신청 | 기존 모든 세션 폐기. 자동 ACTIVE 전환 금지 |
| `WITHDRAWAL_PENDING` | 서비스 탈퇴 수락 또는 카카오 계정 삭제 알림 | 인증 후 처리 상태만 표시 | 재활성화·신규 가입·제품 접근 금지 |
| `DELETED` | 삭제 작업 완료 | 없음 | 해당 User로 복구 금지. 추후 재가입은 새 UUID |

- 약관 재동의는 별도 `required_consents_current` 계산값이다. ACTIVE를 유지하되 가입/설정/약관/로그아웃/탈퇴 외 광고주 API는 차단한다.
- 상태 판정 우선순위: DELETED의 삭제 잠금 → WITHDRAWAL_PENDING → SUSPENDED → REAUTH_REQUIRED → PENDING_SIGNUP → 필수 약관 갱신 → ACTIVE.
- 계정 정지와 재인증 사유가 겹쳐도 정지가 풀리지 않도록 `suspended_at`, `suspension_reason_code`를 별도로 유지한다. 웹훅은 SUSPENDED를 REAUTH_REQUIRED로 덮어쓰지 않는다.
- PENDING_SIGNUP은 마지막 성공 인증부터 7일 후 정리한다. 개인정보 입력 중 이탈한 초안을 DB에 저장하지 않는다. 임시 가입 세션은 30분이다.
- 정지·탈퇴 등 제한 상태도 인증 성공 후 10분짜리 제한 세션으로 `/api/auth/me/`, 문의 안내, 허용된 탈퇴 절차만 이용한다. 일반 업무 권한과 구별한다.

### 2.2 가입과 광고 진행 상태의 분리

`Product.status`의 pending/reviewing/selected/declined와 `Experiment.status`의 draft/running/paused/completed는 기존 값을 유지한다. ACTIVE는 제품 등록 자격일 뿐 선정·집행 승인이 아니다.

- 최초 제품 없는 계정: 「첫 제품을 등록하고 성장 실험을 시작해보세요」.
- 제품 제출 직후: 「접수했어요. 운영팀 검토 후 이 화면에서 결과를 확인할 수 있어요」.
- selected: 「성장 실험 대상으로 선정됐어요. 운영팀의 다음 안내를 확인해주세요」.
- running: 실제로 운영자가 매체 집행을 확인하고 전환한 경우만 「진행 중」.
- 광고주가 제품 선정 상태, 실험 예산·실적·매체·진행 상태를 API로 변경할 수 없다.

## 3. 화면 명세

### 3.1 공통 UI

기존 `docs/design/README.md`의 Pretendard, 화이트, 잉크 `#19231d`, 라임 `#d4f884`를 따른다. 인증 카드 폭은 최대 440px, 모바일 좌우 여백 20px, 터치 타깃은 최소 44px, 주요 CTA 높이 52px다. 카카오 버튼은 공식 디자인 가이드의 제공 에셋과 색·심볼·비율을 유지한다. 브랜드 라임색으로 바꾸지 않는다. [카카오 버튼 디자인 가이드](https://developers.kakao.com/docs/ko/kakaologin/design-guide)

- 320/390/768/1280px에서 가로 넘침이 없어야 한다.
- 실제 button/form/label을 사용하고 키보드·Enter 제출을 지원한다.
- 오류는 해당 필드 하단 및 `role="alert"`, 처리 상태는 `aria-live="polite"`로 알린다.
- 제출 오류 시 첫 오류 필드로 포커스한다. 색상만으로 필수/오류를 구분하지 않는다.
- 법적 문서 보기 후 돌아와도 입력·체크 상태를 유지한다. 체크박스 라벨과 전문 보기 링크를 별도 포커스 대상으로 만든다.
- 앱 로딩 동안 로그인/회원 영역이 번갈아 보이지 않도록 헤더에 고정 크기 skeleton을 쓴다.
- 공개 헤더: 「제품 찾기」, 「광고주 시작하기」. 로그인 완료 헤더: 「내 광고」, 표시 이름 메뉴(계정 설정/로그아웃).
- 인증·계정·접수 페이지에는 검색 색인 금지, 제3자 광고 픽셀 금지, `Cache-Control: private, no-store`를 적용한다.

### 3.2 화면별 계약

| 화면/경로 | 내용과 행동 | 성공/이탈 처리 |
| --- | --- | --- |
| `/` | 기존 URL 입력 유지. 미로그인 CTA 「카카오로 시작하고 제출하기」, 보조문구 「제품 제출은 무료예요. 카카오로 가입 후 접수할 수 있어요」 | URL 형식 검증 → 초안 저장 → `/login`. 로그인 상태이면 제출 확인 화면 |
| `/login` | 로고, 제목 「내 제품의 성장을 시작하세요」, 설명 「카카오 계정 하나로 제품을 등록하고 진행 상황을 확인하세요」, 공식 「카카오로 시작하기」 버튼, 이용약관/개인정보 링크 | CSRF 준비 후 로그인 시작 POST. 카카오 이동 중 「카카오로 이동 중…」 |
| `/signup` | 제목 「포투런에서 사용할 정보를 확인해주세요」, 표시 이름, 필수 동의 2개, 「가입 완료하고 계속하기」 | 성공 목적지 이동. 「가입 취소」는 취소 확인 후 임시 계정 정리 |
| `/consents` | 변경 요약·시행일·구버전 보기, 아직 수락하지 않은 필수 동의만 표시, 「동의하고 계속하기」 | 재동의 저장 후 목적지. 거절 시 로그아웃/탈퇴 접근 가능 |
| `/advertiser` | 제목 「내 광고」, 제품 카드(이름 또는 URL, 상태, 제출일), 「제품 등록」 | 제품 없으면 empty state. 카드 → 상세 |
| `/advertiser/products/new` | URL 입력 및 「제품 제출」. 로그인 전 입력 URL 복원. 안내 「제출 후 운영팀이 검토해요. 광고 집행은 별도 안내 후 진행돼요」 | 명시적 제출로만 생성, 성공 `/advertiser/products/{uuid}` |
| `/advertiser/products/{uuid}` | 제품 URL, 선정 상태, public_note, 제출/수정 시각. 내부 메모 비노출 | 본인 제품만 조회. 없는/타인 제품 동일 404 |
| `/account` | 표시 이름 수정, 로그인 수단 「카카오」, 가입일, 개인정보/동의 내역, 모든 기기 로그아웃, 탈퇴 | 카카오 ID·토큰은 화면에 노출하지 않음 |
| `/account/reconnect` | 「카카오 연결이 해제되어 다시 확인이 필요해요」 및 「이 계정으로 다시 연결하기」 | 최신 카카오 인증 증명 + CSRF + 확인 POST 후 복구. 약관 필요 시 `/consents` |
| `/account/restricted` | 이용 제한 또는 탈퇴 처리 중에 해당하는 고정 설명, 문의 경로, 로그아웃 | 서버의 공개 사유 코드만 렌더링. 내부 운영 메모 비노출 |
| `/account/withdraw` | 소유 제품 수, 진행 실험 유무, 삭제 대상, 보관 안내, 「탈퇴를 진행합니다」 확인 체크, 「카카오로 본인 확인 후 탈퇴」 | §12의 재인증과 탈퇴 검사. 마지막 확정 클릭 전 삭제 없음 |
| `/account/withdrawn` | 「탈퇴 신청이 완료됐어요. 계정 이용이 종료되었으며 데이터 정리를 진행해요」 | 홈 이동. 실제 삭제 완료 전 「모든 정보가 삭제됐어요」 사용 금지 |
| `/s/{token}` | 이전 접수 링크: 조회 + 「카카오 계정으로 관리하기」 | §11의 소유권 확인 절차. 로그인만으로 자동 귀속하지 않음 |

### 3.3 가입 폼 정확한 검증

- `display_name`: trim 후 Unicode NFC 정규화, 1~30 Unicode 코드포인트, 줄바꿈·제어문자 금지. 중복 허용. HTML은 출력 시 escape. placeholder 「예: 민수, 포투런 팀」. 실명 요구 금지.
- 필수 체크 1: 「[필수] 서비스 이용약관에 동의합니다」.
- 필수 체크 2: 「[필수] 개인정보 수집·이용에 동의합니다」. 수집 항목·목적·보유기간·거부 시 가입 불가 사항을 전문에 명시한다. 개인정보 처리방침은 별도 링크로 제공한다.
- 두 체크는 기본 미선택. MVP에는 마케팅 동의나 전체 동의가 없다.
- 버튼은 요청 중에만 disabled. 미입력 클릭 시 「표시 이름을 입력해주세요」, 미동의 시 「필수 항목에 동의해주세요」를 표시한다.
- 서버에서 현재 약관 버전과 일치하는지 재검사한다. 가입 중 버전이 바뀌면 입력 이름 유지, 변경된 항목만 체크 해제하고 최신 전문을 표시한다.
- 온보딩 완료 페이지를 따로 끼우지 않는다. 이동한 화면에서 「가입이 완료됐어요」 토스트를 1회 표시한다.

### 3.4 돌아가기·초안·오류

- 로그인 전 URL은 `sessionStorage["porturun:submission-draft:v1"] = {url, createdAt, draftId}`에 저장한다. 보관 24시간, 같은 탭 한정. 토큰·개인정보 입력값은 저장하지 않는다. URL 저장 불가 환경은 메모리만 사용하고 유실 가능 안내를 한다.
- URL은 카카오 `state`, 쿼리스트링, 분석 이벤트에 넣지 않는다. 인증 후 새 제품 화면에서 초안을 복원하며 자동 제출하지 않는다.
- 성공적으로 제품을 생성한 뒤에만 초안을 삭제한다. 취소·네트워크 실패·세션 만료 시 유지한다. 다른 계정 로그인 시 제출 화면에 현재 표시 이름을 명시한다.
- 모바일도 동일 탭 REST 리다이렉트를 기본으로 한다. 카카오톡 미설치 시에도 카카오 웹 로그인으로 진행 가능해야 한다. 팝업 전용 로그인이나 SDK 설치를 MVP의 전제로 두지 않는다.
- 카카오 인증 화면에서 뒤로가기/취소: 「카카오 로그인이 취소됐어요. 원할 때 다시 시작할 수 있어요」와 재시도 버튼.
- 쿠키 차단/브라우저 변경으로 인증 문맥 유실: 「로그인 정보를 확인할 수 없어요. 쿠키를 허용하고 같은 브라우저에서 다시 시도해주세요」. state 검증을 생략하지 않는다.
- 이미 ACTIVE이면 `/login`, `/signup` 진입 시 서버 상태에 맞춰 목적지로 이동. PENDING은 `/signup`, 제한 계정은 제한 화면으로 이동한다.
- 다른 카카오로 로그인하려면 먼저 현재 서비스 세션을 종료하고 「다른 카카오 계정으로 계속」에서 `prompt=login`을 사용한다. 이전 계정 제품 이전은 발생하지 않는다.

## 4. 인증 아키텍처

### 4.1 채택안

**Django가 소유하는 OAuth Authorization Code + 서버 저장 세션**을 채택한다. Next.js는 화면과 동일 출처 프록시 역할이다. NextAuth/Auth.js, 브라우저 JWT, localStorage 인증 토큰은 도입하지 않는다.

```text
브라우저 https://<서비스도메인>
  ├─ /login, /signup, /advertiser/*  → Next.js
  ├─ /api/*                        → Django
  └─ /admin/*                      → Django 운영자 인증
Django → kauth.kakao.com / kapi.kakao.com
Django → PostgreSQL: 사용자·OAuth시도·세션·동의·작업큐
```

- 공개 callback은 `${PUBLIC_SITE_URL}/api/auth/kakao/callback/` 한 곳이다. 내부 `http://django:8100` 주소를 redirect_uri로 사용하지 않는다.
- 개발 등록값: `http://localhost:3100/api/auth/kakao/callback/`. localhost와 127.0.0.1을 섞지 않는다.
- 개발/스테이징/운영 카카오 앱과 키를 분리한다. 앱이 바뀌면 회원번호 범위도 달라지므로 운영 앱 교체는 단순 환경변수 변경으로 처리하지 않는다.
- 카카오 OIDC는 MVP에서 사용하지 않는다. 액세스 토큰으로 서버가 조회한 `/v2/user/me`의 회원번호를 식별자로 쓴다. provider ID를 프론트 요청 본문에서 신뢰하지 않는다.
- 카카오 인증 코드를 서버에서 토큰으로 교환하고 사용자 정보를 조회하는 방식은 공식 REST 로그인 절차를 따른다. [카카오 REST API](https://developers.kakao.com/docs/ko/kakaologin/rest-api)

### 4.2 세션 정책

- 기본 Django User를 유지하고 별도 Profile을 OneToOne로 연결한다. 이미 존재하는 admin 데이터 때문에 `AUTH_USER_MODEL`을 교체하지 않는다.
- 광고주 User는 `username="adv_" + UUID.hex`, `set_unusable_password()`, `is_staff=False`, `is_superuser=False`. 카카오 ID를 username으로 쓰지 않는다. 제한 상태는 Profile로 검사하고 DELETED에서 `is_active=False`로 전환한다.
- 서비스 쿠키: `sessionid`, `HttpOnly=True`, `Secure=True`(로컬 HTTP만 False), `SameSite=Lax`, `Path=/`, Domain 미지정. 서버 세션은 DB 엔진 사용.
- ACTIVE 세션: 무활동 7일 / 최초 인증 후 절대 30일 중 먼저 도달하면 만료. 매 요청에서 session의 `last_seen_at`, `authenticated_at`을 검사하고 갱신은 최대 5분에 한 번 수행한다. DB 만료 일시는 `min(now+7일, authenticated_at+30일)`.
- PENDING 가입 세션 30분, 제한 세션 10분, 민감 작업용 재인증 증명 5분. 모두 서버 시각 UTC 기준.
- 인증 성공, 가입 완료, 재인증 시 session key 회전 및 CSRF token 갱신. 프론트는 전환 후 CSRF bootstrap을 다시 호출한다.
- 모든 광고주 요청에서 Profile 상태와 `session.auth_version == profile.auth_version`을 DB 기준 검사한다. 불일치 시 세션 폐기. 정지·탈퇴·외부 연결 해제·모든 기기 로그아웃은 auth_version을 증가시킨다.
- 운영자 세션은 광고주 자격이 아니다. 카카오 로그인으로 staff와 광고주를 병합하지 않는다. 같은 브라우저에서 광고주 로그인하면 Django 세션 사용자도 바뀐다는 점을 운영 가이드에 알린다.

### 4.3 CSRF와 공개 API

- `/api/auth/csrf/`는 `get_token(request)`를 호출하여 쿠키를 설정하고 JSON `{csrf_token}`을 반환한다. 이후 unsafe 요청은 `X-CSRFToken`과 `credentials: "same-origin"`을 사용한다.
- 로그인 시작·가입·재동의·설정·로그아웃·재연결·탈퇴는 익명/제한 세션에도 CSRF를 강제한다. DRF SessionAuthentication이 익명 요청 CSRF를 자동 보장한다고 가정하지 않는다. 별도 `csrf_protect` Django view 또는 명시적 검증을 사용한다.
- 광고주 DRF API는 SessionAuthentication과 `IsActiveAdvertiser` permission을 명시한다. 401 계약을 유지하려면 authenticate_header를 제공하는 커스텀 SessionAuthentication/예외 매핑을 구현한다. DRF 기본 동작의 익명 403에 의존하지 않는다.
- `/api/health/`, `/api/options/`, `/api/visits/`, `/api/matches/`, `/api/go/{token}/`는 기존 공개 정책을 명시적으로 유지한다. 익명 추천에는 광고주 권한을 요구하지 않는다.
- OAuth callback은 GET + state 검증, 카카오 웹훅은 전용 인증으로 보호한다. 웹훅만 CSRF 예외 처리하며 일반 계정 API 전체에 csrf_exempt를 적용하지 않는다.
- 동일 출처 배포가 기본이므로 광범위한 CORS 허용은 추가하지 않는다. HTTPS 프록시에서 신뢰 가능한 forwarded host/proto와 Set-Cookie 전달을 검증한다.

## 5. OAuth 서버 처리 상세

### 5.1 시작

`POST /api/auth/kakao/start/` JSON `{intent:"login"|"switch"|"withdraw"|"reconnect", return_to?:string}`.

1. Origin·CSRF·요청 제한 검사. withdraw는 기존 ACTIVE/SUSPENDED/REAUTH_REQUIRED의 제한 세션도 허용하지만 기존 인증 사용자와 반드시 바인딩한다. reconnect는 기존 제한 세션의 사용자에 바인딩한다. 세션이 없다면 일반 login에서 identity를 확인한 뒤 재연결 절차로 안내한다.
2. `return_to`는 `/advertiser`, `/advertiser/products/new`, `/account` 또는 본인 제품 상세 형식만 허용한다. 생략한 경우만 `/advertiser`, 명시한 값이 유효하지 않으면 400 INVALID_RETURN_TO. scheme, host, `//`, 역슬래시, 제어문자, percent-encoding 우회, 임의 query를 거부한다. 최종 권한도 다시 검사한다.
3. 32바이트 CSPRNG state 및 브라우저 바인딩용 난수를 생성한다. 바인딩 쿠키 `ptr_oauth_browser`는 HttpOnly/Secure/Lax/Path=/, 10분. 서버에는 둘의 SHA-256만 저장한다.
4. OAuthAttempt에 목적, 기존 user_id(재인증 시), 세션 식별 해시, 목적지, 10분 만료, 미소비 상태를 저장한다. 브라우저 바인딩은 살아 있는 동안 재사용하고 state는 시도마다 새로 만든다. 같은 브라우저 최대 5개 동시 시도.
5. `{authorization_url}` 반환 → 브라우저 `location.assign()`. 카카오 주소 구성은 서버만 수행한다.
6. 인가 파라미터: `response_type=code`, `client_id=KAKAO_REST_API_KEY`, 고정 `redirect_uri`, 원본 state. `scope`는 생략하고 Developers 동의항목도 추가 개인정보 없이 설정한다. switch/withdraw는 `prompt=login`.
7. PKCE는 현재 채택한 카카오 REST 계약에 확인되지 않은 파라미터를 임의 추가하지 않는다. 이 설계는 confidential server의 secret, 엄격한 redirect_uri, 일회성 state, 브라우저 바인딩을 사용한다. 향후 지원이 공식 확인되면 S256 추가를 별도 검토한다.

### 5.2 Callback

`GET /api/auth/kakao/callback/?code=...&state=...` (에러도 같은 엔드포인트).

1. state 존재·형식·만료·미소비·브라우저 바인딩을 검사한다. `UPDATE ... WHERE consumed_at IS NULL AND expires_at > now RETURNING ...`로 처리 권한을 원자적으로 획득한다.
2. 실패 시 세션 생성 없이 `/login?reason=oauth_expired`로 303. provider의 원문 에러를 URL에 복사하지 않는다. 유효한 state의 access_denied는 소비 후 취소 화면으로 이동한다.
3. 카카오 토큰 엔드포인트에 form POST: `grant_type=authorization_code`, REST 키, 고정 redirect_uri, code, client_secret. Client secret은 서버 비밀 저장소에서 가져온다.
4. 받은 access_token으로 `GET https://kapi.kakao.com/v2/user/me` 호출. 양의 정수 id 검증 후 십진 문자열로 정규화한다. JS Number로 변환해 정밀도를 잃지 않도록 프론트에는 provider ID를 보내지 않는다.
5. 외부 호출 timeout은 연결 3초·읽기 7초. 코드 교환은 결과 불명인 경우 자동 재시도하지 않고 새 로그인부터 시작한다. 사용자 정보 GET만 5xx/일시 네트워크 오류에서 최대 1회 재시도한다. 실패 시 반쪽 User를 만들지 않는다.
6. identity lock 기준으로 §6 트랜잭션을 실행한다. 외부 HTTP 호출 동안 DB transaction/row lock을 유지하지 않는다.
7. 기존 세션 사용자와 다른 카카오가 로그인된 경우, withdraw/reconnect는 `ACCOUNT_MISMATCH`로 종료하고 원래 사용자를 변경하지 않는다. 일반 login은 이미 로그인한 다른 사용자가 있으면 `ACCOUNT_SWITCH_REQUIRED`; 로그아웃을 먼저 요구한다.
8. login은 상태별 세션 생성·회전 및 §2 목적지로 303 이동한다. withdraw/reconnect는 user/session/intent/auth_version에 묶인 일회성 ReauthProof를 발급하여 각각 탈퇴/재연결 화면으로 복귀하고, 이 단계에서 탈퇴하거나 ACTIVE로 복구하지 않는다. REAUTH_REQUIRED 사용자의 일반 login도 재연결 목적의 증명을 발급하고 `/account/reconnect`로 보낸다.
9. access_token/refresh_token은 처리 메모리에서 폐기하고 DB·세션·로그에 저장하지 않는다. 서비스 로그인 유지에는 자체 세션만 사용한다. 연결 해제는 서버 어드민 키 기반 작업으로 처리한다.
10. callback 응답은 `Cache-Control: no-store`, `Referrer-Policy: no-referrer`. callback에 분석 스크립트나 일반 HTML 페이지를 넣지 않는다. 프록시·APM에서 query 전체를 마스킹한다.

동일 callback 재전송은 다시 토큰 교환하거나 계정을 생성하지 않는다. 이미 성공한 동일 브라우저·동일 결과 사용자 세션이면 저장된 목적지로 이동할 수 있고, 그 외는 로그인 재시작을 안내한다. 별도 탭에서 다른 identity 결과가 도착하면 계정을 조용히 전환하지 않는다.

## 6. 데이터 모델과 트랜잭션

ID는 새 도메인 모델에서 UUID 사용. Django User PK는 기존 정수 유지. 시간은 timezone-aware UTC 저장, 화면은 Asia/Seoul 표시.

| 모델 | 필수 필드·제약 |
| --- | --- |
| `AccountProfile` | id UUID, user OneToOne PROTECT, status, display_name varchar(30), auth_version int default 1, suspended_at nullable, suspension_reason_code nullable, last_authenticated_at, signup_completed_at nullable, withdrawal_requested_at nullable, deleted_at nullable, created_at/updated_at |
| `SocialIdentity` | id UUID, user FK PROTECT, provider=`kakao`, provider_app_id varchar(32), provider_subject varchar(64), linked_at, unlinked_at nullable. UNIQUE(provider, provider_app_id, provider_subject), UNIQUE(user, provider). 사용자 응답에 비노출 |
| `AdvertiserAccount` | id UUID, owner_user OneToOne PROTECT, created_at. 계정 이름은 display_name을 화면에 사용, 별도 필수 입력 없음 |
| `Product` 추가 | advertiser FK nullable PROTECT, receipt_enabled bool, receipt_disabled_at nullable. 신규 귀속 제품은 receipt_enabled=False, 기존 미귀속 제품만 True. 기존 receipt_token 컬럼은 호환성 때문에 유지하되 비활성 토큰으로 접근 불가 |
| `ConsentDocument` | id UUID, key(`service_terms`/`personal_data_collection`), version, immutable body, body_sha256, effective_at, requires_acceptance bool. UNIQUE(key,version). 적용된 버전 내용 수정 금지 |
| `ConsentAcceptance` | id UUID, user FK PROTECT, document FK PROTECT, accepted_at, source(`signup`/`renewal`), request_id. UNIQUE(user,document). IP·User-Agent 원문은 동의 증적으로 별도 보관하지 않음 |
| `OAuthAttempt` | state_hash unique, browser_hash, intent, bound_user nullable, bound_session_hash nullable, return_to, created_at/expires_at/consumed_at, result_user nullable, result_path nullable |
| `ReauthProof` | id UUID, token_hash unique, user, session_hash, purpose=`withdraw`/`reconnect`, authenticated_at, oauth_started_at, auth_version, expires_at, used_at nullable. 원본은 세션 안에만 보관 |
| `IdempotencyRecord` | id UUID, user, operation, key UUID, request_hash, response_status, response_body, created_at/expires_at. UNIQUE(user,operation,key). 24시간 TTL |
| `OwnershipClaim` | id UUID, product FK, claimant FK, status(pending/approved/rejected), evidence_reference, decided_by nullable, decision_reason nullable, created_at/decided_at. 제품당 pending 신청 1개, 원문 비밀 증빙은 넣지 않음 |
| `AccountJob` | id UUID, user nullable, kind(unlink/purge/stop_ads/reconcile_unlink), generation UUID, payload 암호화 필요 시 사용, status, attempts, next_run_at, last_error_code, created_at/completed_at. UNIQUE(kind,generation) |
| `UnlinkEvent` | id UUID, app_id, subject(암호화 저장), referrer_type, received_at, processed_at, result_code. 공식 고유 이벤트 ID가 없으므로 영구 payload 해시 중복 제거 금지 |
| `AuditEvent` | id UUID, actor_user nullable, target UUID nullable, action, result_code, request_id, created_at. 토큰·표시 이름·URL·본문 미저장 |
| `IdentityDeletionLock` | identity HMAC unique, key_version, expires_at, deletion_job UUID. 원본 subject와 분리, 삭제 처리 중 및 완료 후 24시간 재가입 차단용 |

### 6.1 인증 완료 트랜잭션

- `(provider,app,subject)`마다 PostgreSQL transaction advisory lock 또는 동등한 직렬화 잠금을 잡는다. 아직 identity 행이 없는 경우도 직렬화해야 한다.
- 삭제 잠금 확인 → 기존 identity 조회. 없으면 User + PENDING Profile + Identity를 **하나의 transaction**으로 생성한다. AdvertiserAccount는 아직 만들지 않는다.
- DB unique 제약을 최종 방어로 사용한다. 충돌은 savepoint rollback 뒤 기존 identity를 다시 조회한다. 중간 User 고아 레코드를 남기지 않는다.
- 재로그인은 기존 Profile의 표시 이름이나 동의 기록을 카카오 정보로 덮어쓰지 않는다.
- 로그인과 연결 해제/탈퇴 작업도 같은 identity 잠금 규약을 사용한다. 새 세션 발급 직전에 status/auth_version을 다시 확인한다.

### 6.2 가입 완료 트랜잭션

1. 임시 세션과 PENDING 상태, CSRF, 이름, 최신 필수 문서 버전을 검증한다.
2. Profile `SELECT FOR UPDATE`. ACTIVE이면 같은 가입 완료 결과를 200으로 반환한다. 이미 완료된 요청으로 표시 이름을 다시 수정하지 않는다.
3. AdvertiserAccount 생성, ConsentAcceptance 2개 생성, display_name 저장, status=ACTIVE, signup_completed_at 저장을 원자적으로 커밋한다.
4. 세션 회전, ACTIVE 세션 수명 설정. HTTP 응답 유실 후 재요청은 기존 계정·작업 공간을 반환한다.
5. 다른 세션이 먼저 가입 완료했다면 현재 요청도 새 ACTIVE 세션으로 승격하되 최신 DB 이름을 반환한다.

### 6.3 제품 생성 트랜잭션

- 서버가 현재 ACTIVE 사용자의 AdvertiserAccount를 가져온다. 요청의 advertiser/user/status/receipt_token 등 허용하지 않은 필드는 400으로 거부한다.
- 기존 `SubmissionSerializer`의 `normalize_url`/`public_url` 검증을 재사용한다. URL을 서버에서 자동 fetch하지 않는다.
- `Idempotency-Key` UUID 필수. 동일 사용자·operation·key의 요청을 DB 잠금으로 직렬화한다. request_hash는 검증·정규화한 URL의 canonical JSON을 SHA-256한 값이다.
- 같은 key+같은 본문은 저장된 동일 product_id와 201을 반환한다. 다른 본문은 409 `IDEMPOTENCY_CONFLICT`.
- Product 생성과 성공 응답 IdempotencyRecord 저장을 같은 transaction으로 수행한다. 최초 실패 rollback 시 key도 예약 상태로 남기지 않는다.
- 서로 다른 key로 같은 URL을 제출하는 것은 허용한다. 다른 광고주 URL의 존재나 소유자를 알려주지 않는다.
- 신규 Product는 advertiser 설정, receipt_enabled=False, status=pending. receipt_token은 내부 호환 값일 뿐 응답에 포함하지 않는다.

### 6.4 브라우저 경합과 민감 작업 재시도

- 동일 브라우저의 서로 다른 identity callback은 identity 잠금만으로 직렬화되지 않는다. OAuth 브라우저 바인딩 레코드(`OAuthBrowser`: browser_hash unique, accepted_user nullable, generation UUID, expires_at)를 두고 callback 최종 세션 발급 transaction에서 먼저 잠근다. 잠금 순서는 항상 OAuthBrowser → identity 잠금 → Profile이다.
- 최초 성공 사용자와 다른 결과는 ACCOUNT_SWITCH_REQUIRED로 거부한다. 로그인 성공 후에도 바인딩 레코드는 남은 OAuthAttempt의 만료까지 유지한다. 명시적 logout/switch는 현재 브라우저의 기존 generation에 속한 미완료 시도를 취소하고 새 generation을 만든다. 이미 취소된 callback은 세션을 다시 생성할 수 없다.
- 탈퇴 IdempotencyRecord도 (user,operation,key)로 직렬화하며 요청 해시는 confirm과 retention_notice_version으로 계산한다. 상태 전환·증명 소비·작업 생성·202 결과 저장을 같은 transaction으로 수행한다. 같은 사용자의 인증된 재요청이면 같은 결과를 반환하고, 쿠키가 사라진 요청에는 개인정보 없는 401을 반환한다. Idempotency-Key 자체를 인증 자격으로 사용하지 않는다.
- 재연결 POST는 Profile 잠금 하에 증명의 subject 귀속·auth_version·만료를 확인하고 ACTIVE로 전환한다. 세션을 회전하고 기준 auth_version을 새로 저장한다. 이미 동일 증명으로 복구한 상태에서 응답만 유실된 재요청은 현재 ACTIVE 세션을 확인하여 같은 next_path를 반환한다.
- `next_path`는 시작 시 저장한 return_to를 새 세션으로 복사해 가입/동의/재연결이 끝날 때까지 유지한다. 중간 절차는 원래 목적지를 덮어쓰지 않는다. 최종 이동 후 소비한다.

## 7. API 계약

JSON API는 trailing slash를 사용한다. 인증 관련 응답은 모두 no-store. 에러 공통 형식:

```json
{
  "error": {
    "code": "CONSENT_VERSION_CHANGED",
    "message": "약관이 변경됐어요. 내용을 확인해주세요.",
    "fields": {"consents": "최신 약관 동의가 필요해요."},
    "request_id": "서버가 생성한 UUID"
  }
}
```

오류 메시지를 클라이언트 분기 키로 쓰지 않고 code로 분기한다. csrf 거절도 가능한 한 이 형식으로 매핑한다.

| Method / API | 입력 | 정상 응답 | 접근/대표 오류 |
| --- | --- | --- | --- |
| GET `/api/auth/csrf/` | 없음 | 200 `{csrf_token}` + 쿠키 | 공개, 요청 제한 |
| POST `/api/auth/kakao/start/` | §5.1 | 200 `{authorization_url}` | CSRF 필수, 400 INVALID_RETURN_TO, 403 CSRF_FAILED |
| GET `/api/auth/kakao/callback/` | 카카오 query | 303 내부 화면 | §5.2 |
| GET `/api/auth/me/` | 없음 | 200 아래 형식 | 익명도 200 `{authenticated:false}` |
| GET `/api/account/consent-documents/` | 없음 | 200 `{documents:[{id,key,version,body_sha256,effective_at,body,requires_acceptance}]}` | 공개. 현재 적용 버전만; 미래 시행 문서는 별도 전문 URL |
| POST `/api/account/signup/complete/` | 아래 형식 | 200 `{account_id,next_path}` | PENDING/이미 완료한 동일 사용자. 400, 401, 409 버전 변경 |
| DELETE `/api/account/signup/` | 없음 | 202 `{status:"WITHDRAWAL_PENDING"}` | PENDING만; 동일 삭제 파이프라인, 세션 종료 |
| POST `/api/account/consents/` | `{consents:[{key,version,accepted:true}]}` | 200 `{required_consents_current:true,next_path}` | ACTIVE, 최신 버전 재검사 |
| PATCH `/api/account/profile/` | `{display_name}` | 200 `{display_name}` | ACTIVE, 400 검증 |
| POST `/api/account/reconnect/` | `{confirm:true}` | 200 `{next_path}` | REAUTH_REQUIRED + 동일 identity 5분 증명 + CSRF |
| POST `/api/auth/logout/` | 없음 | 204 | 익명 포함 CSRF 필수, 현재 세션 flush |
| POST `/api/auth/logout-all/` | 없음 | 204 | 인증/제한 세션, auth_version 증가·현재 flush |
| GET `/api/advertiser/products/` | `page` 양의 정수 | 200 `{count,next,previous,results:[...]}` | ACTIVE + 최신 동의. 페이지 20, created_at DESC/id DESC |
| POST `/api/submissions/` | `{url}` + Idempotency-Key | 201 `{id,url,status,status_label,public_note,created_at,updated_at}` | ACTIVE + 최신 동의, 401/403/409/429 |
| GET `/api/advertiser/products/{uuid}/` | 없음 | 200 제품 상세 | ACTIVE + 최신 동의, 본인 scope의 404 |
| GET `/api/submissions/{token}/` | 기존 UUID 토큰 | 200 기존 ReceiptSerializer | 미귀속·활성·이전 기간만. 그 외 404 |
| POST `/api/account/ownership-claims/` | `{receipt_token}` | 202 `{claim_id,status:"pending"}` | ACTIVE + 최신 동의, 유효한 미귀속 제품만 |
| GET `/api/account/ownership-claims/` | 없음 | 200 `{results:[{id,status,created_at}]}` | 본인 신청만, page 20 |
| GET `/api/account/withdrawal-preview/` | 없음 | 200 `{product_count,running_experiment_count,can_withdraw,blockers,retention_notice_version}` | ACTIVE/제한 세션, 최신 동의 불필요 |
| POST `/api/account/withdraw/` | `{confirm:true,retention_notice_version}` + Idempotency-Key | 202 `{status:"WITHDRAWAL_PENDING"}` + 쿠키 제거 | 5분 일회성 재인증 증명, 409 진행 실험/안내 변경 |
| POST `/api/webhooks/kakao/unlink/` | form app_id/user_id/referrer_type | 200, 3초 이내 | 전용 인증. 위조 401, 앱 불일치 403, 저장 실패 503 |

`GET /api/auth/me/` 인증 응답 예:

```json
{
  "authenticated": true,
  "user": {"id": "profile-uuid", "display_name": "민수"},
  "status": "ACTIVE",
  "advertiser_account": {"id": "advertiser-uuid"},
  "required_consents_current": true,
  "next_path": "/advertiser",
  "session_expires_at": "2026-09-16T12:00:00Z"
}
```

PENDING/제한 사용자는 advertiser_account가 null일 수 있다. authenticated=true는 업무 권한을 보장하지 않는다. USER 정수 PK, provider subject, 내부 정지 메모는 반환하지 않는다.

가입 입력 예:

```json
{
  "display_name": "민수",
  "consents": [
    {"key": "service_terms", "version": "2026-09-09.v1", "accepted": true},
    {"key": "personal_data_collection", "version": "2026-09-09.v1", "accepted": true}
  ]
}
```

위 날짜는 버전 형식 예시다. 클라이언트는 문서 API에서 받은 실제 버전을 보내며 하드코딩하지 않는다. `accepted:false`, 키 중복, 필수 누락, 알 수 없는 버전/필드 모두 검증 오류다.

제품 목록/상세 공개 필드: `id,url,name,status,status_label,public_note,created_at,updated_at`. 기존 상세에는 없는 name을 생성 응답에 추가해도 된다. `internal_notes`, receipt_token, 타 광고주 정보, 원본 Visit은 항상 제외한다. MVP에 광고주 실험 성과 API는 추가하지 않는다.

## 8. 권한과 리다이렉트

- API 미인증은 401 `AUTH_REQUIRED`, 가입 미완료는 403 `SIGNUP_REQUIRED`, 약관은 403 `CONSENT_REQUIRED`, 정지는 403 `ACCOUNT_SUSPENDED`, 재연결은 403 `REAUTH_REQUIRED`, 탈퇴 중은 403 `WITHDRAWAL_PENDING`.
- 프론트 route guard는 UX용이다. Django API가 매번 실제 권한을 검사한다. 브라우저에서 account_id나 uuid를 바꾸어도 타인 데이터가 조회되어서는 안 된다.
- 제품 조회는 `Product.objects.filter(advertiser__owner_user=request.user)`에서 찾는다. 일단 전체 제품 조회 후 프론트가 숨기는 방식 금지.
- `/advertiser/*`와 `/account/*` SSR 서버 fetch는 필요한 세션 쿠키만 명시적으로 동일 backend에 전달하고 cache=no-store를 사용한다. 익명 응답이나 다른 사람 응답을 Next.js 캐시에 저장하지 않는다.
- 401 발생 시 현재 폼 초안을 먼저 보존하고 `/login`으로 이동한다. API 응답이 지정한 임의 URL을 그대로 실행하지 않고 허용된 목적지만 이동한다.
- 선택적 폴링 대신 창 focus/visibility 복귀 시 me를 재조회한다. BroadcastChannel로 로그아웃을 다른 탭에 알린다. 즉시 UI 비우기는 편의이며 서버 auth_version 검증은 항상 필요하다.
- 로그아웃 후 브라우저 뒤로가기로 오래된 개인 화면이 잠깐 나타나지 않도록 bfcache 복귀 시 me 검사 전 개인 콘텐츠를 숨긴다.

## 9. 오류·동시성·장애 정책

| 조건 | 서버 처리 | 사용자 표현/복구 |
| --- | --- | --- |
| 카카오 동의 취소 | state 소비, 계정 미생성 | 취소 안내, 같은 초안으로 재시도 |
| state 누락·변조·만료·브라우저 불일치 | 인증 처리 중단, 보안 이벤트 | 로그인 다시 시작 |
| 토큰 교환 결과 불명 | 동일 code 재교환 금지 | 「로그인을 완료하지 못했어요. 다시 시도해주세요」 |
| 카카오 사용자 정보에 id 없음/잘못된 타입 | 생성 중단, PROVIDER_INVALID_RESPONSE | 재시도 + 운영 알림 |
| 카카오 429/5xx | 실패율 집계, 무한 재시도 금지 | 「카카오 연결이 원활하지 않아요. 잠시 후 다시 시도해주세요」 |
| 카카오 장애, 기존 ACTIVE 세션 유효 | 세션 유지 | 기존 광고주 업무 계속 허용 |
| 가입 두 번 클릭·여러 탭 동시 가입 | unique+Profile lock | 계정/공간/필수 동의 각 1개 |
| 제품 제출 timeout 후 재시도 | 동일 Idempotency-Key 재사용 | 동일 제품 상세로 이동 |
| 동의 문서가 요청 중 개정 | 409 CONSENT_VERSION_CHANGED | 이름 유지, 변경 동의 재확인 |
| 재인증에서 다른 카카오 사용 | 증명 미발급, 계정 미변경 | 「현재 계정에 연결된 카카오로 다시 확인해주세요」 |
| 서버/DB 실패 | 원자적 rollback, request_id | 입력 유지, 재시도 |
| 이미 정지된 계정의 외부 unlink | auth_version 증가, 정지 유지 | 정지 해제 우회 불가 |

초기 요청 제한: OAuth 시작 IP 20회/10분·브라우저 10회/10분, callback IP 60회/10분, 가입 완료 세션 10회/10분, 제품 제출 계정 10회/시간·IP 30회/시간, 귀속 신청 계정 5회/일. 429는 Retry-After를 반환한다. 신뢰 프록시 개수는 실제 배포에 맞추고 사용자 제공 X-Forwarded-For를 그대로 신뢰하지 않는다. 다중 Django 프로세스에서 공유되는 게이트웨이 제한을 사용한다. 프로세스 로컬 캐시를 전역 제한으로 간주하지 않는다.

## 10. 로그아웃·재로그인·정지

### 10.1 로그아웃

- 일반 로그아웃은 포투런의 현재 세션만 폐기한다. 카카오 전체 로그인 세션 종료나 서비스 연결 해제를 수행하지 않는다.
- 화면: 「로그아웃했어요」 → `/login`. 같은 카카오로 다시 시작하면 별도 가입 없이 기존 데이터로 돌아온다.
- 모든 기기 로그아웃은 auth_version 증가 후 현재 쿠키 제거. 다른 기기의 다음 요청부터 거부한다.
- 카카오 토큰 만료와 포투런 세션 만료는 별개다. 카카오 refresh_token으로 서비스 세션을 무기한 연장하지 않는다.

### 10.2 이용 정지

운영자는 전용 service 함수로 reason_code, 설명, actor를 기록하고 Profile 잠금 하에 SUSPENDED·auth_version을 갱신한다. admin에서 status를 직접 수정하는 일반 폼은 막는다. 정지 해제도 감사 이벤트를 남긴다. 현재 running 실험은 같은 제한 처리에서 paused로 전환하고 외부 매체 중지 확인 작업을 반드시 생성한다. 이 paused는 서비스 내 노출 중지이며 매체 중지 완료를 뜻하지 않는다. 서비스 DB 정지는 외부 광고비 지출을 자동 중지하지 않는다.

## 11. 기존 비회원 제품의 이전

### 11.1 출시 시점 변경

- 기존 Product는 advertiser=NULL, receipt_enabled=True로 migration한다. 신규 제품은 반드시 소유자와 함께 생성한다.
- 새 배포 즉시 비회원 POST `/api/submissions/`는 401로 변경한다. 기존 프론트와의 배포 순서는 §16을 따른다.
- 기존 `/s/{token}`은 `LEGACY_RECEIPT_SUNSET_AT`까지 현재 수준의 조회만 유지한다. 기본 종료는 계정 기능 출시일 + 90일. 종료 일시는 UTC 환경값으로 고정하고 화면에 한국 날짜로 표시한다.
- 안내: 「이 접수를 카카오 계정에서 관리할 수 있어요. 기존 링크 조회는 YYYY년 M월 D일까지 지원해요」.
- 조회 가능 토큰이라는 사실만으로 소유권을 자동 부여하지 않는다. 과거 링크가 공유됐을 수 있다.

### 11.2 귀속 절차

1. 기존 링크에서 로그인 후 돌아와 명시적으로 「내 계정으로 관리 신청」을 클릭한다. token은 state/return_to에 넣지 않고 같은 탭 임시 저장 후 POST 본문으로 전달한다. 성공/만료 시 지운다.
2. 서버는 미귀속·receipt_enabled·종료 전 조건을 확인하고 OwnershipClaim 생성. 로그인 후에는 저장된 legacy token이 있으면 가입/동의 완료 다음에 `/s/{token}`으로 복귀하되, 서버 return_to를 확장하지 않고 같은 탭 저장값의 UUID 형식을 검증하여 프론트가 이동한다. 동일 신청자·제품의 기존 pending 요청은 같은 결과 반환. 타인이 신청 중인 경우 신청자 정보를 숨기고 409 `CLAIM_UNAVAILABLE`.
3. UI는 「접수 관리 권한을 확인하고 있어요. 운영팀 안내를 기다려주세요」. 아직 제품 목록에 소유 제품으로 표시하지 않는다.
4. 운영자는 제품 도메인 관리 증명(DNS TXT에 운영자가 발급한 일회성 nonce 게시, 유효기간 7일) 또는 기존에 확인된 계약/운영 관계를 검증한다. 운영자가 DNS를 확인하고 evidence_reference에 확인 결과·시각을 기록한다. 사용자가 임의 제출한 URL을 서버가 fetch하는 기능은 만들지 않는다.
5. 승인 service는 Product `SELECT FOR UPDATE`, 아직 owner 없음 재검사 → advertiser 지정 → receipt_enabled=False, receipt_disabled_at 저장, receipt_token 회전 → Claim 승인과 감사 로그를 같은 transaction에 커밋한다.
6. 이후 이전 토큰 조회는 소유자에게도 404. 로그인 계정의 제품 상세로만 접근한다. 신청 이력에서 approved 확인 후 제품 목록 새로고침.
7. 이미 귀속된 제품을 다른 사용자에게 자동 재귀속하지 않는다. 분쟁은 운영자 수동 확인 대상이다.
8. 종료 후 미귀속 제품은 공개 추천 후보에서 제외하고 진행 실험은 중지 확인 대상으로 보낸다. 연결된 이력과 보관 근거를 확인한 뒤 §13 정책으로 정리한다. DB 행을 일괄 CASCADE 삭제하지 않는다.

## 12. 카카오 연결 해제와 회원 탈퇴

### 12.1 연결 해제 웹훅

Developers에 POST form 웹훅을 등록한다. 카카오의 연결 해제 통지에는 app_id, user_id, referrer_type이 포함되며 Authorization 어드민 키 검증 및 3초 이내 응답이 필요하다. 서비스가 연결 해제 API를 직접 호출한 경우 이 웹훅을 기다리지 않는다. [카카오 웹훅](https://developers.kakao.com/docs/ko/kakaologin/callback)

1. HTTPS, `Authorization: KakaoAK <대표 어드민 키>` constant-time 비교, app_id allowlist, 필드 타입과 요청 크기를 검사한다. 키/헤더/body를 로그에 남기지 않는다.
2. 짧은 transaction에서 UnlinkEvent 저장, 해당 Profile의 auth_version 증가 및 상태 제한, 후속 작업 생성 후 200. running 실험은 서비스 내 paused로 바꾸고 외부 매체 중지 확인 작업을 만든다. 인증된 미등록/이미 삭제 사용자 통지도 개인정보 생성 없이 200.
3. `UNLINK_FROM_APPS`, `UNLINK_FROM_ADMIN`은 REAUTH_REQUIRED. 기존 사업 데이터는 즉시 공개/접근 중지하고 30일 안에 재연결 또는 정리할 수 있게 한다. 서비스 필수 계약·데이터 정책에 이 기한을 고지한다.
4. `ACCOUNT_DELETE`, `FORCED_ACCOUNT_DELETE`는 WITHDRAWAL_PENDING으로 전환하여 개인정보 정리를 시작한다. running 실험이 있어도 카카오 측 철회를 거절하지 않는다. 내부 추천은 즉시 중지하고 외부 중지 긴급 작업 생성.
5. `INCOMPLETE_SIGN_UP`은 PENDING에 한해 가입 취소 처리. ACTIVE로 받은 경우 상태를 REAUTH_REQUIRED로 제한하고 운영 확인한다. 알 수 없는 referrer_type은 재인증 제한+운영 검토로 처리한다.
6. 웹훅에는 신뢰할 수 있는 발생 시각·고유 이벤트 ID가 없다고 가정한다. 동일 payload를 영구 dedupe하면 나중의 정상 해제를 놓치므로, 수신 건은 기록하되 상태 변경과 작업 실행을 idempotent하게 만든다.
7. 지연/중복 웹훅으로 최근 재연결이 다시 제한될 수 있다. 이때 파괴적 삭제를 곧바로 반복하지 않는다. 계정 삭제 알림도 최근 새 인증과 충돌하면 우선 접근 제한 후 `reconcile_unlink` 운영 검토를 거쳐 삭제를 확정한다. 사용자는 재연결 안내를 받고, 판정 불명 시 자동 ACTIVE 복구는 하지 않는다.
8. 카카오 인증 시작 시점 이전 웹훅은 재연결 확인으로 해소할 수 있다. 해당 시도 시작 이후 새 웹훅이 들어오면 증명을 무효화하여 인증부터 다시 요구한다. ReauthProof에 기준 auth_version을 저장하고 비교한다.

재연결은 같은 카카오 subject의 인증 성공 + 별도 확인 POST로만 가능하다. 재연결/정지 해제만으로 paused 실험을 running으로 자동 복구하지 않는다. 운영자가 매체 상황을 확인한 뒤 별도로 재개한다. 필수 동의는 서비스 문서 기준 재검사한다. 30일 미복구 계정은 탈퇴 정리 작업으로 전환한다. 신규 카카오 계정으로 이전 데이터를 복구해주는 셀프서비스는 제공하지 않는다.

### 12.2 사용자가 요청한 탈퇴

1. withdrawal-preview로 제품 수·running 실험·보관 안내를 표시한다. 공개 업무 API 접근이 제한된 정지/재연결 계정에도 탈퇴 경로는 제공한다.
2. running 실험이 있으면 `can_withdraw=false`, blocker=`RUNNING_EXPERIMENT`. 문구 「진행 중인 광고가 있어 운영팀의 집행 중지 확인이 필요해요」. 문의 경로를 제공한다.
3. 운영자가 외부 광고 매체의 실제 중지를 확인한 후 Experiment를 paused/completed로 변경하고 감사 로그를 남긴다. DB 값만 변경하면 중지 완료로 간주하는 자동 기능은 만들지 않는다.
4. 탈퇴 가능 상태에서 `intent=withdraw`, `prompt=login`으로 카카오 재인증. 기존 subject와 일치해야 한다. 증명은 5분, 현재 세션·사용자·목적·auth_version에 묶인다.
5. 돌아온 탈퇴 화면에서 영향과 확인 체크를 다시 보여주고 **「계정 탈퇴 확정」** 클릭으로 POST. 재인증만으로 탈퇴시키지 않는다.
6. Profile 잠금 아래 현재 running 여부·상태·안내 버전·증명을 다시 검사한다. 운영자 Experiment 시작도 같은 owner Profile 잠금을 먼저 잡고 ACTIVE 확인 후 생성/전환하도록 하여 경합을 막는다.
7. WITHDRAWAL_PENDING, auth_version 증가, 모든 소유 Product의 공개 추천/접수 접근 차단, 삭제 잠금, unlink/purge 작업을 하나의 transaction으로 커밋한다. 재인증 증명 소비, 세션 flush 후 202.
8. 이 문서 적용 이후 `active_experiments()`는 소유 제품이면 owner Profile ACTIVE 및 삭제 미진행 조건을 추가한다. 미귀속 legacy 제품은 이전 종료 전만 기존 조건으로 허용한다. 기존 추천 클릭(`/go`)에도 같은 차단 조건을 적용한다.
9. worker가 서버 앱 어드민 키로 `/v1/user/unlink`를 호출한다. 연결 해제는 카카오 토큰 폐기·동의 철회를 수반한다. [카카오 연결 해제 API](https://developers.kakao.com/docs/ko/kakaologin/rest-api#unlink)
10. 이미 연결 해제된 상태는 확인 가능한 공식 오류에 한해 성공으로 분류한다. timeout/알 수 없는 오류는 성공으로 간주하지 않는다. 1분→5분→30분→2시간→6시간 재시도, 24시간 미완료는 운영 경보 및 계속 재시도.
11. 사용자 정보 정리는 외부 API 장애로 무기한 지연하지 않는다. 기본 24시간 내 로컬 개인정보 삭제, unlink에 필요한 subject만 암호화 작업 payload로 최대 7일 유지. 이후 수동 장애 처리하며 접근 제한과 감사 이벤트를 유지한다.
12. 삭제 완료 후 DELETED, User is_active=False. identity·표시 이름·세션 제거. FK를 가진 최소 내부 식별자만 보관 정책에 따라 남긴다. 삭제 완료 후 24시간의 재가입 잠금이 끝나면 새 카카오 인증으로 새 계정 생성 가능하며 이전 제품은 복구하지 않는다.

탈퇴 요청 응답 유실 시 이미 세션이 폐기됐을 수 있다. 프론트는 무조건 재가입시키지 않고 다시 로그인하여 WITHDRAWAL_PENDING 안내를 확인하도록 한다. 삭제 작업의 성공 여부는 sessionStorage 값으로 판정하지 않는다.

## 13. 개인정보·동의·보관 규칙

다음 기간은 **이 기능의 제품/운영 기본 설계값**이며 법정 보관기간을 의미하지 않는다. 수집·이용 전문과 처리방침의 최종 문안·보관 근거는 출시 전 확정해야 한다. 현재 수집하지 않는 결제정보나 주민등록번호에 대한 임의 보관 의무를 만들어 구현하지 않는다.

| 데이터 | 저장 목적 | 기본 정리 |
| --- | --- | --- |
| 카카오 subject/app_id | 유일한 로그인 식별 | 가입 유지 중. 탈퇴 시 identity 삭제, unlink 작업 암호화본 최대 7일 |
| 표시 이름 | 계정 화면 표시 | 탈퇴 수락 후 24시간 내 삭제 |
| 카카오 이메일/닉네임/사진/전화번호 | 수집하지 않음 | SDK/API 전체 응답을 저장하지 않음 |
| OAuthAttempt | 인증 무결성·재전송 방지 | 만료 10분, 생성 24시간 후 삭제 |
| 임시 PENDING 계정 | 가입 이어가기 | 마지막 인증 후 7일, unlink 작업 후 삭제 |
| 서비스 세션 | 서비스 인증 | 각 TTL 또는 철회, 만료 세션 일 1회 삭제 |
| ReauthProof | 민감 작업 확인 | 5분 만료, 24시간 후 삭제 |
| IdempotencyRecord | 중복 제품/탈퇴 방지 | 24시간 후 삭제; 탈퇴 때 제품 응답도 삭제 |
| 동의 증적 | 적용 문서와 동의 시점 증명 | 가입 중 유지. 탈퇴 후 별도 보관 근거가 없는 MVP는 24시간 내 삭제 |
| 제품·실험·개인정보 포함 메모 | 신청·서비스 제공 | 즉시 비공개. 탈퇴 후 24시간 내 개인정보/URL/메모 삭제 또는 비식별 집계로 전환; 분쟁 보존은 승인 근거·만료일을 가진 별도 제한 저장소 |
| Visit·Recommendation | 익명 추천 측정 | 기존 90일 유지. 탈퇴 제품에 대한 추천은 즉시 노출 차단, 소유자 연결/URL로 재식별되지 않도록 정리 |
| 보안 감사 이벤트 | 장애·오용 조사 | 90일. 직접 식별자 삭제/가명화, 원문 IP/UA·토큰 미기록 |
| UnlinkEvent | 연결 해제 처리 | 처리 후 subject 삭제, 결과·시각만 30일 |
| IdentityDeletionLock | 삭제 작업 경합 차단 | 완료 후 24시간. unlink 미완료면 7일까지 자동 연장; 이후 미완료 작업을 운영자가 안전하게 종료할 때까지 최소 HMAC 잠금만 제한 보관하고 매일 검토 |
| DB 백업 | 장애 복구 | 기본 30일 순환 만료. 복구 시 삭제 작업 목록을 재적용한 뒤 트래픽 개방 |

- Product/Experiment는 PROTECT 참조가 있으므로 일괄 사용자 CASCADE 삭제를 사용하지 않는다. 최소 UUID 및 통계용 수치만 남기는 경우 URL/name/tagline/description/public_note/internal_notes/hypothesis/learnings/conversion_definition 등 자유 텍스트를 함께 검사·제거한다.
- 계정 UUID와 삭제 완료 작업 ID를 담은 제한된 삭제 목록을 최소 백업 수명 동안 유지하여 복원 후 개인정보가 되살아나지 않게 한다. 일반 운영자가 조회할 수 없도록 제한한다.
- 공개 개인정보 처리방침, 필수 수집·이용 동의문, 실제 purge 코드의 항목과 기간이 일치해야 한다.
- 필수 서비스 동의 철회 요청은 탈퇴 흐름으로 연결한다. 동의 기록 자체를 사용자가 수정/삭제하는 API는 제공하지 않는다.
- 개인정보 전문 및 서비스 약관은 `/privacy`, `/terms`, `/legal/personal-data`에 공개하고 버전별 URL을 유지한다. 서비스 이용 연령·계약 주체 등 정책은 법적 검토 후 전문에 반영한다. 카카오 로그인만으로 연령/사업자/실명을 검증했다고 간주하지 않는다.

## 14. 작업 큐·운영 도구·관측

### 14.1 최소 인프라

Redis/Celery가 현재 없으므로 PostgreSQL AccountJob과 Django management command `process_account_jobs`를 기본으로 한다. 별도 worker 프로세스가 30초 간격으로 due 작업을 읽고 `select_for_update(skip_locked=True)`로 lease를 획득한다. 외부 호출 전 lease를 커밋하고, 작업 종료 후 결과를 저장한다. lease 2분, 중단된 worker 작업은 만료 후 재획득한다. 모든 작업은 중복 실행에 안전해야 한다.

- `purge_account_data`: 최소 일 1회, 24시간 삭제 목표를 맞추기 위해 실제 실행 간격은 1시간.
- `cleanup_auth_records`: 1시간마다 OAuth·증명·멱등 레코드·만료 세션 정리.
- `expire_pending_signups`: 매일 7일 미완료·30일 미재연결 계정 처리.
- AccountJob unlink는 저장된 삭제 generation과 최신 identity를 대조한다. 구세대 삭제 작업이 재가입한 계정을 unlink하지 않도록 삭제 잠금 해제 전에 작업을 완료/취소한다.
- 외부 광고 중지 작업은 자동 매체 API 대신 운영 체크리스트다. 완료 처리에는 운영자와 확인 시각이 필요하다.

### 14.2 관리자 기능

Profile 조회(상태·가입일·최근 인증일), 정지/해제, 귀속 신청 심사, 탈퇴 작업 조회/재시도, 매체 중지 확인 기능을 제공한다. provider subject는 평소 마스킹한다. 원문 접근은 필요한 전용 운영 권한에만 허용하며 감사 이벤트를 남긴다. 비밀번호 설정·직접 owner 변경·직접 동의 기록 편집은 비활성화한다.

### 14.3 이벤트와 지표

- 이벤트: auth_start, auth_callback_succeeded/failed, signup_viewed, signup_completed, consent_required/accepted, product_submitted, ownership_claim_requested/decided, logout, unlink_received, withdrawal_requested/completed.
- 이벤트 필드: event_id, occurred_at, request_id, internal_profile_uuid(필요 시), coarse_device_type, result_code, 진입 분류(header/submission/legacy). 제품 URL·카카오 id·토큰·이름·원문 에러는 금지한다.
- signup_completed, product_submitted는 transaction commit 이후 서버에서 기록한다. 이벤트 중복은 고유 event_id로 제거한다.
- 가입 완료율: 신규 PENDING 생성 사용자 중 24시간 이내 ACTIVE가 된 비율. 기존 사용자 재로그인을 분모에 넣지 않는다.
- 최초 제출 전환율: 신규 ACTIVE 중 24시간 내 첫 제품 생성 사용자 비율. 제출 요청 수가 아니라 사용자 수 기준.
- 인증 실패율, callback p95, state 실패 급증, unlink backlog age, 24시간 초과 개인정보 삭제 작업을 관측한다.
- 초기 경보: 5분 동안 provider 실패율 10% 이상이면서 시도 20건 이상, 삭제 목표 24시간 초과 1건 이상, 인증되지 않은 웹훅 급증. 값은 운영 후 조정 가능하지만 토큰 로그 수집으로 해결하지 않는다.

## 15. 검증 시나리오와 완료 기준

Django 테스트는 PostgreSQL에서 unique·잠금·transaction 경합을 검증한다. SQLite 테스트만 통과하고 동시성이 검증됐다고 보고하지 않는다. 카카오 호출은 adapter를 mock한 자동 테스트와 별도 테스트 앱의 실제 브라우저 검증을 나눈다.

| ID | Given / When | 반드시 확인할 결과 |
| --- | --- | --- |
| A01 | 신규 카카오, 이메일/프로필 scope 없음 | PENDING → 이름·동의 → ACTIVE, User/Identity/공간 각 1개 |
| A02 | 같은 카카오 재로그인 | 기존 제품 유지, 가입 폼 생략, 표시 이름 보존 |
| A03 | 카카오 취소/뒤로가기 | User 생성 안 됨, URL 초안 유지, 재시도 가능 |
| A04 | 가입 폼 중 이탈 후 재로그인 | PENDING 재사용, 중복 사용자 없음 |
| A05 | 필수 동의 누락·구버전·체크 위조 | 가입/업무 차단, 올바른 필드 오류 |
| A06 | state 변조·다른 브라우저·TTL 초과·재전송 | 인증 거부, code 재교환/새 계정 생성 없음 |
| A07 | 두 탭에서 같은 identity 동시 최초 인증·가입 | User/Identity/공간 unique 및 원자성 |
| A08 | 두 탭에서 서로 다른 카카오 인증 | 묵시적 계정 전환 없음, 재인증 identity mismatch 거부 |
| A09 | 세션 고정 시도, 가입/로그인 성공 | session key·CSRF 회전, 이전 세션 권한 없음 |
| A10 | 익명으로 CSRF 없는 로그인 시작/가입/로그아웃 | 403, DRF 익명 CSRF 우회 없음 |
| A11 | 타 사용자 product UUID·account_id 주입 | 404 또는 허용 필드 오류, 정보 노출 없음 |
| A12 | 같은 Idempotency-Key로 제품 중복 POST | Product 1개, 동일 201 본문. 다른 본문 409 |
| A13 | 제품 POST 성공 직후 네트워크 유실 | 재시도 후 같은 제품, 초안은 확인된 성공 후 삭제 |
| A14 | 최신 약관으로 전환 | 기존 ACTIVE의 업무 API 403, 재동의 후 원래 목적지 |
| A15 | 카카오 장애 중 기존 유효 서비스 세션 | 기존 업무 계속 가능, 신규 로그인은 안내 |
| A16 | 로그아웃/모든 기기 로그아웃/7일 idle/30일 절대 만료 | 해당 범위의 세션 거부, 뒤로가기로 개인정보 노출 없음 |
| A17 | 기존 접수 토큰으로 귀속 신청·승인 | 자동 귀속 없음, 승인 후 기존 토큰 404, 본인 목록 노출 |
| A18 | 다른 신청자 귀속 경합·종료된 legacy 링크 | 소유권 중복/유출 없음, 정해진 409/404 |
| A19 | 위조 웹훅·잘못된 app_id | 변경 없음, 401/403 |
| A20 | 정상·중복·지연 unlink | 3초 이내 durable 처리, 세션 무효화, 정지 해제 우회/오삭제 없음 |
| A21 | 외부 연결 해제 후 동일 카카오 재인증 | 명시 확인 후 복구. 미복구 30일 정리 |
| A22 | 탈퇴 재인증에서 다른 계정/만료/재사용 | 탈퇴 거부, 원래 계정 변경 없음 |
| A23 | 탈퇴 검사와 실험 시작 동시 실행 | 잠금으로 직렬화, running 상태 탈퇴 수락 경합 없음 |
| A24 | running 실험 사용자 탈퇴 | 중지 확인 안내. 카카오 측 계정 삭제는 긴급 중지·삭제 흐름 |
| A25 | 탈퇴 중 카카오 API 장애·worker 재시작 | 세션 차단 유지, 재시도, 개인정보 24시간 정리, 중복 실행 안전 |
| A26 | 삭제 후 재가입 및 오래된 unlink 작업 | 잠금 중 차단, 해제 후 새 UUID, 이전 제품 복구/새 계정 unlink 없음 |
| A27 | 공개 `/find`, visits/matches/go | 비회원 흐름 유지, 정지/탈퇴 제품의 신규 추천·이동 차단 |
| A28 | SSR·프록시·callback·APM·analytics 검사 | 쿠키 전달 정상, 사용자간 캐시 공유/토큰·URL 로그 누출 없음 |
| A29 | 모바일 Safari/Chrome·카카오 인앱·카카오톡 미설치 | 같은 탭 로그인 완료, 취소/쿠키 제한 시 명확한 복구 안내 |
| A30 | 320/390/768/1280px·키보드·스크린리더 | 넘침 없음, 레이블/오류/로딩/포커스 정상 |
| A31 | 기존 Django admin 사용자 | 관리자 유지, 카카오 자동 병합/광고주 staff 권한 생성 없음 |
| A32 | 삭제 후 백업 복구 리허설 | 삭제 목록 재적용, 개인정보·세션 복원 노출 없음 |

완료 판정: 위 시나리오 통과, 기존 growth 테스트 통과, Django migration check 통과, Next.js typecheck/build 통과, 카카오 테스트 앱의 실제 성공/취소/웹훅/탈퇴 검증 증적, 개인정보·약관 및 운영 문의 경로 게시. 구현 시 테스트 결과와 미지원 브라우저가 있다면 별도 릴리스 기록에 남긴다.

## 16. 구현 순서와 파일 변경 지도

### 16.1 권장 변경 위치

| 위치 | 구현 내용 |
| --- | --- |
| `ptr_django/accounts/` 신규 app | models, migrations, serializers, views, permissions, authentication, urls, admin |
| `accounts/services/kakao.py` | 카카오 HTTP adapter, timeout, 응답 검증, 오류 분류 |
| `accounts/services/auth.py` | OAuth 시도·세션·동시성·재인증 |
| `accounts/services/signup.py` | 필수 동의·가입 원자적 완료 |
| `accounts/services/withdrawal.py` | 탈퇴·웹훅·삭제 잠금·작업 생성 |
| `accounts/services/ownership.py` | 기존 접수 귀속 신청·승인 |
| `accounts/management/commands/` | worker·cleanup·pending 정리 |
| `ptr_django/config/settings.py`, `urls.py` | app 등록, auth URL, 세션/CSRF/환경 설정 |
| `growth/models.py`, migration | Product 소유자·접수 링크 플래그 |
| `growth/views.py`, serializers | 제출 인증·멱등성, 조회 scope, 공개 추천 소유자 상태 필터 |
| `growth/admin.py` | owner 직접 변경 제한, 실험 시작 잠금, 귀속/중지 service 사용 |
| `ptr_nextjs/src/app/login`, `signup`, `consents`, `account/*`, `advertiser/*` | §3 화면과 route guard |
| `ptr_nextjs/src/components/submit-form.tsx`, `shell.tsx` | 가입 진입·초안·회원 헤더 |
| `ptr_nextjs/src/lib/api.ts` | HTTP method 옵션, CSRF, 204 처리, 오류 code |
| `ptr_nextjs/src/app/s/[token]/` | legacy 기한·귀속 신청 |
| `ptr_nextjs/src/app/privacy`, `terms`, `legal/personal-data` | 처리방침·약관·동의 전문 |
| `.env.example`, `docker-compose.yml`, README | 변수 이름, worker, 실행·운영 안내. 실제 키 커밋 금지 |

### 16.2 단계별 배포

1. DB 백업·기존 미귀속 제품/진행 실험 수 확인. nullable FK와 새 테이블을 먼저 배포한다. 기존 User/admin 마이그레이션은 변경하지 않는다.
2. 카카오 테스트 앱·callback·웹훅·worker 구성 및 인증/가입 API를 배포한다. 기능 플래그 `ADVERTISER_KAKAO_ENABLED=False`에서는 새 진입을 닫고 기존 동작을 유지한다.
3. 새로운 프론트, 동의 전문, 로그인/신규 제출 보호를 준비한다. 새로운 프론트는 feature config를 보고 같은 플래그로 동작하도록 한다.
4. 전환 직전 짧게 신규 제출을 maintenance 상태(503 + Retry-After)로 닫는다. 프론트 배포·인증 강제·플래그 활성화 후 다시 연다. 카카오 계정 기능 공개 이후 익명 신규 제출을 허용하는 시간차를 만들지 않는다.
5. 실제 테스트 광고주로 가입→제출→로그아웃→재로그인 확인. 운영 데이터에서 삭제 테스트하지 않는다. legacy 기한과 문의 경로를 확인한다.
6. 24시간 인증 오류·전환·소유권·worker 지연 관측 후 일반 운영으로 전환한다.
7. 롤백은 **신규 제출/가입 진입을 잠시 닫고 인증을 지원하는 직전 버전으로 복귀**한다. 계정 도입 전 익명 제출 버전으로 되돌리거나 귀속 제품의 receipt_enabled를 다시 True로 만들지 않는다. 추가한 데이터·소유권은 보존한다.

## 17. 출시 전 확정값과 점검

서비스 도메인이나 사업 운영 정보는 저장소에 확인되지 않아 임의로 지어내지 않는다. 개발 구현은 위 기본값으로 진행하되 아래 값이 없으면 운영 릴리스를 열지 않는다.

| 항목 | 책임/확정 내용 |
| --- | --- |
| `PUBLIC_SITE_URL` | 운영 담당: HTTPS 단일 출처 실도메인 |
| `KAKAO_APP_ID`, `KAKAO_REST_API_KEY`, `KAKAO_CLIENT_SECRET` | 운영 담당: 환경별 앱, 카카오 로그인 활성화, callback 정확히 등록, secret 활성화 |
| `KAKAO_ADMIN_KEY`, `KAKAO_WEBHOOK_ADMIN_KEY` | 운영 담당: API용 앱 어드민 키와 웹훅용 대표 키를 구분해 설정; 동일 값이어도 역할별 설정 유지 |
| 카카오 앱 동의항목 | 개발/운영: 회원번호 외 추가 scope 없이 실제 신규 계정 로그인 검증, 앱 자동 연결 기본 흐름 사용, OIDC/수동 가입완료 설정을 임의 활성화하지 않음 |
| `LEGACY_RECEIPT_SUNSET_AT` | 운영 담당: 기능 공개일+90일의 고정 종료일 |
| `ACCOUNT_JOB_ENCRYPTION_KEY`, `IDENTITY_HMAC_KEY` | 운영 담당: 비밀 저장소와 키 버전/회전 절차 |
| 약관·수집 이용 전문·처리방침 | 서비스 책임자: 사업자/운영자 정보, 문의 창구, 이용 연령 정책, 보유기간·분쟁 보존 근거·외부 연결 해제 정책 확정 |
| 운영 문의 경로 | 서비스 책임자: 실제 운영되는 URL/이메일. 예시 주소나 작동하지 않는 문의 버튼으로 출시 금지 |
| 운영자 실험 중지/귀속 심사 | 운영 담당: 매체 중지 확인 및 DNS/기존 관계 확인 담당자 지정 |
| 삭제·백업 | 운영 담당: 24시간 삭제 worker, 30일 백업 순환, 복구 후 삭제 재적용 리허설 |

사업자 확인, 결제수단, 광고 매체 권한 위임은 실제 유료 집행 기능을 도입할 때 **제품별 집행 준비 단계**에 추가한다. 이 단계가 생겨도 카카오 단일 계정 생성과 개인 광고주의 기본 가입 흐름은 유지한다.

## 18. 근거와 해석 범위

- 저장소: `README.md`, `docs/design/README.md`, `ptr_nextjs/src/components/submit-form.tsx`, `ptr_nextjs/src/lib/api.ts`, `ptr_nextjs/next.config.ts`, `ptr_nextjs/src/app/privacy/page.tsx`, `ptr_django/config/settings.py`, `growth/models.py`, `growth/views.py`, `growth/serializers.py`, `growth/admin.py`를 확인했다.
- [카카오 로그인 이해하기](https://developers.kakao.com/docs/ko/kakaologin/common): 카카오 인증과 서비스 회원 처리를 분리하는 기준.
- [카카오 로그인 REST API](https://developers.kakao.com/docs/ko/kakaologin/rest-api): 인가 코드·토큰·사용자 정보·재인증·연결 해제 요청의 외부 계약.
- [카카오 로그인 웹훅](https://developers.kakao.com/docs/ko/kakaologin/callback): 외부 연결 해제 인증·필드·응답 시간.
- [카카오 로그인 디자인 가이드](https://developers.kakao.com/docs/ko/kakaologin/design-guide): 공식 버튼 사용 기준.
- 공식 문서 확인일: 2026-09-09. 세션 기간, 최소 가입 필드, 자체 상태, API 경로, 삭제 기한, 소유권 이전, UI 문구는 포투런을 위한 **이 문서의 설계 결정**이다. 카카오가 강제하는 정책이나 법률의 확정 해석으로 취급하지 않는다.
