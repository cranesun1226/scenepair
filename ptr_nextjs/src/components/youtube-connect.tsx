"use client";

import { useId } from "react";
import { LegalNotice } from "./ui";

export function YouTubeIcon() {
  return <svg width="20" height="20" viewBox="0 0 24 24" aria-hidden="true"><path fill="currentColor" d="M23.5 6.2a3 3 0 0 0-2.1-2.1C19.5 3.5 12 3.5 12 3.5s-7.5 0-9.4.6A3 3 0 0 0 .5 6.2 31.3 31.3 0 0 0 0 12a31.3 31.3 0 0 0 .5 5.8 3 3 0 0 0 2.1 2.1c1.9.6 9.4.6 9.4.6s7.5 0 9.4-.6a3 3 0 0 0 2.1-2.1A31.3 31.3 0 0 0 24 12a31.3 31.3 0 0 0-.5-5.8ZM9.6 15.6V8.4L15.8 12Z" /></svg>;
}

/** YouTube OAuth 시작 폼. 콘솔 채널 탭과 인증 퍼널이 공유한다. */
export function OAuthForm({ csrf, configured, mode = "add", channelId, label = "YouTube 채널 연결", compact = false }: { csrf: string; configured: boolean; mode?: string; channelId?: string; label?: string; compact?: boolean }) {
  const consentId = useId();
  return <form method="post" action="/api/auth/youtube/start/" className="oauth-form" onSubmit={e => { e.currentTarget.querySelector("button[type=submit]")?.setAttribute("disabled", ""); }}>
    <input type="hidden" name="csrfmiddlewaretoken" value={csrf} /><input type="hidden" name="mode" value={mode} />
    {channelId ? <input type="hidden" name="channel_id" value={channelId} /> : null}
    {!compact ? <p id={consentId} className="action-consent">연결하면 채널 분석을 위한 읽기 전용 데이터를 수집합니다.</p> : null}
    {!compact ? <LegalNotice /> : null}
    <button className="button youtube-button" disabled={!configured || !csrf} aria-describedby={compact ? undefined : consentId} type="submit"><YouTubeIcon />{label}</button>
  </form>;
}
