/** 카카오 로그인 버튼의 말풍선 심볼. 디자인 가이드에 따라 형태·비율을 바꾸지 않는다. */
export function KakaoSymbol() {
  return (
    <svg
      className="kakao-symbol"
      width="20"
      height="20"
      viewBox="0 0 24 24"
      aria-hidden="true"
      focusable="false"
    >
      <path
        fill="currentColor"
        d="M12 3C6.5 3 2 6.5 2 10.8c0 2.8 1.9 5.2 4.7 6.6l-1 3.7c-.1.3.2.5.5.3l4.3-2.9h1.5c5.5 0 10-3.5 10-7.7S17.5 3 12 3Z"
      />
    </svg>
  );
}
