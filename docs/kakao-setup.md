# 카카오 단일 계정 설정

포투런의 가입·로그인은 카카오만 사용한다. 같은 카카오 식별자는 기업·유튜버에서 같은 계정으로 식별하지만, 역할별 세션·CSRF 쿠키·권한은 분리한다. 이메일이 같아도 서로 다른 카카오 계정을 합치지 않는다. YouTube는 가입 후 연결하는 읽기 전용 분석 기능이다.

## 환경 파일

`.env.example` 순서대로 로컬 `.env`를 설정한다. 실제 값은 출력·커밋하지 않는다. 운영은 서버 전용 `/etc/porturun/production.env`에 저장하고 권한 `600`을 유지한다.

- `KAKAO_APP_ID`: 사용하는 앱의 ID
- `KAKAO_REST_API_KEY`, `KAKAO_CLIENT_SECRET`: 카카오 서버 인증
- `KAKAO_ADMIN_KEY`: 연결 해제 웹훅의 인증 헤더 검증
- `KAKAO_IDENTITY_HMAC_KEY`: 32자 이상의 별도 무작위 키. 기존 가입자의 식별에 사용하므로 임의로 교체하지 않는다.

설정 순서는 Django → PostgreSQL → Kakao → YouTube → 서비스 알림 SMTP → OpenAI다. 운영 전용 호스트·ACME 항목은 앞에 둔다. SMTP는 직장 이메일 인증과 알림 전달 수단이며 Google Workspace 계정 가입을 요구하지 않는다.

## 카카오 콘솔

기존 앱에서 카카오 로그인을 사용하고 아래 리디렉션 URI를 정확히 등록한다. 비밀키 화면이나 기존 키는 변경하지 않는다.

```text
http://localhost:3100/api/auth/kakao/callback/
http://localhost:3200/api/business/auth/kakao/callback/
https://influencer.porturun.com/api/auth/kakao/callback/
https://advertiser.porturun.com/api/business/auth/kakao/callback/
```

닉네임과 카카오계정 이메일은 선택 동의로 사용할 수 있다. 전화번호는 앱의 추가 권한 승인이 필요할 수 있다. 해당 권한이 없거나 사용자가 동의하지 않아도 가입할 수 있으며, 계정 연락처에서 이메일·전화번호를 직접 등록한다. 카카오가 제공한 유효·인증 이메일만 수신 확인된 주소로 처리한다. 직접 등록한 이메일은 별도 인증 링크로 확인하며 전화번호는 인증된 번호로 표시하지 않는다.

연결 해제 웹훅은 `https://porturun.com/api/webhooks/kakao/unlink/`에 POST하도록 설정한다. 기존 `/api/auth/kakao/unlink/` 경로와 GET 방식도 호환 지원한다. `Authorization: KakaoAK <어드민 키>`와 `app_id`, `user_id`를 검증한다. 정상 요청은 기존 세션·YouTube 수집을 중지하고 연락처와 채널 데이터를 정리한다. 기업·거래 기록은 자동 삭제하지 않는다. 연결을 해제한 뒤 새 카카오 인증·동의로 다시 시작할 수 있다.

가입·로그인 동의, 추가 개인정보 권한과 실제 메일 발송은 사용자가 직접 승인한 범위에서만 진행한다. 전화번호 제공이나 카카오 로그인만으로 상대방에게 카카오톡을 자동 발송할 수 있다고 가정하지 않는다.

## 연락처와 기업 인증

가입 후 계정 연락처에서 서비스 연락용 이메일·전화번호를 변경·삭제할 수 있다. 연락처 변경에는 서비스 진행 연락을 위한 동의를 기록한다. 이메일 알림은 별도 선택이며 수신 확인된 주소로만 발송한다. 광고성 안내는 발송하지 않는다. 알림을 켜지 않거나 이메일 발송이 준비되지 않아도 서비스 내 알림은 확인할 수 있다.

기업 인증은 사이트와 도메인이 일치하는 직장 이메일의 일회용 링크 수신 확인 또는 자료 검수로 처리한다. 카카오 연락 이메일과 같은 주소여도 직장 메일 수신을 별도로 확인한다. 인증 링크는 30분간 유효하며 계정에 귀속하고 URL fragment로 전달해 접근 로그에 남기지 않는다.

## 이전 계정 초기화

마이그레이션은 이전 Google 가입 계정의 접근을 중지하고 Google 가입 식별 모델을 제거한다. 기존 채널·거래 기록은 자동 삭제하지 않는다. 배포 DB 백업을 검증한 후 아래 명령으로 계획을 먼저 확인한다.

```text
python manage.py reset_legacy_accounts
python manage.py reset_legacy_accounts --apply --backup-confirmed
```

비활성 `google_` 계정만 대상으로 하며 관리자·카카오 계정·기업 또는 제안 기록이 있는 계정은 보호한다. YouTube 승인 철회에 실패하면 초기화를 중단해 재시도할 수 있도록 기록을 보존한다. DB 전체나 Docker 볼륨은 초기화하지 않는다.

## 검증

`just check`와 `scripts/test-production`으로 인증 경계·마이그레이션·타입·빌드·운영 이미지·보안 쿠키·백업 복원을 검증한다. 실제 카카오 가입과 YouTube 권한 승인은 사용자가 브라우저에서 직접 완료하고 로컬·운영 반환 화면을 확인한다.

참고: [카카오 REST 로그인](https://developers.kakao.com/docs/ko/kakaologin/rest-api), [카카오 동의항목 설정](https://developers.kakao.com/docs/ko/kakaologin/prerequisite#scope)
