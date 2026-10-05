"use client";

import { useId, useRef, useState, type FormEvent } from "react";
import { legalContent } from "@/lib/legal";
import { startYouTubeConnection } from "@/lib/youtube-connect";
import { message } from "@/lib/creator-api";
import { LegalNotice } from "./ui";

export function YouTubeIcon() {
  return (
    <svg width="20" height="20" viewBox="0 0 24 24" aria-hidden="true">
      <path
        fill="currentColor"
        d="M23.5 6.2a3 3 0 0 0-2.1-2.1C19.5 3.5 12 3.5 12 3.5s-7.5 0-9.4.6A3 3 0 0 0 .5 6.2 31.3 31.3 0 0 0 0 12a31.3 31.3 0 0 0 .5 5.8 3 3 0 0 0 2.1 2.1c1.9.6 9.4.6 9.4.6s7.5 0 9.4-.6a3 3 0 0 0 2.1-2.1A31.3 31.3 0 0 0 24 12a31.3 31.3 0 0 0-.5-5.8ZM9.6 15.6V8.4L15.8 12Z"
      />
    </svg>
  );
}

/** YouTube OAuth 시작 폼. 콘솔 채널 탭과 인증 퍼널이 공유한다. */
export function OAuthForm({
  csrf,
  configured,
  mode = "add",
  channelId,
  label = "채널 연결",
  compact = false,
}: {
  csrf: string;
  configured: boolean;
  mode?: string;
  channelId?: string;
  label?: string;
  compact?: boolean;
}) {
  const consentId = useId();
  const [accepted, setAccepted] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const submitting = useRef(false);
  const privacy = legalContent.documents.privacy;
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (submitting.current || !accepted || !configured || !csrf) return;
    submitting.current = true;
    const data = new FormData(event.currentTarget);
    setBusy(true);
    setError("");
    try {
      window.location.assign(await startYouTubeConnection(data, csrf));
    } catch (e) {
      setError(e instanceof Error ? e.message : message("REQUEST_FAILED"));
      submitting.current = false;
      setBusy(false);
    }
  }
  return (
    <form
      method="post"
      action="/api/auth/youtube/start/"
      className="oauth-form"
      data-form-navigation
      onSubmit={submit}
    >
      <input type="hidden" name="csrfmiddlewaretoken" value={csrf} />
      <input type="hidden" name="mode" value={mode} />
      <input type="hidden" name="privacy_version" value={privacy.version} />
      <input type="hidden" name="privacy_hash" value={privacy.hash} />
      {channelId ? <input type="hidden" name="channel_id" value={channelId} /> : null}
      <label id={consentId} className="action-consent">
        <input
          type="checkbox"
          className="check"
          name="consent"
          value="yes"
          checked={accepted}
          onChange={(e) => setAccepted(e.target.checked)}
          required
        />{" "}
        <span>
          <a href="/privacy" target="_blank" rel="noreferrer">
            연동 정보 처리 안내
          </a>
          와{" "}
          <a href="https://www.youtube.com/t/terms" target="_blank" rel="noreferrer">
            YouTube 이용약관
          </a>
          을 확인했습니다. 채널·영상과 조회·성과·시청자 집계를 읽기 전용으로 수집하여 내 분석 화면을
          제공하는 데 동의합니다. 광고주 제공은 별도로 선택합니다.
        </span>
      </label>
      {!compact ? <LegalNotice /> : null}
      {error ? <p role="alert">{error}</p> : null}
      <button
        className="button youtube-button"
        disabled={!configured || !csrf || !accepted || busy}
        aria-describedby={consentId}
        type="submit"
      >
        <YouTubeIcon />
        {busy ? "연결 중…" : label}
      </button>
    </form>
  );
}
