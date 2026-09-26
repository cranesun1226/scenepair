"use client";

import * as Sentry from "@sentry/nextjs";
import { useEffect } from "react";

import "./globals.css";
import "./interaction.css";

/** 루트 레이아웃까지 깨졌을 때 보여줄 최후의 에러 화면. */
export default function GlobalError({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  useEffect(() => {
    Sentry.captureException(error);
  }, [error]);
  return (
    <html lang="ko">
      <body>
        <main id="main" className="pivot-page error-page">
          <h1>화면을 불러오지 못했습니다.</h1>
          <p>잠시 후 다시 시도해 주세요.</p>
          <div className="empty-actions">
            <button className="button primary" type="button" onClick={() => reset()}>
              다시 시도
            </button>
          </div>
        </main>
      </body>
    </html>
  );
}
