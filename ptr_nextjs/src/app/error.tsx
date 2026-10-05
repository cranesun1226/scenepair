"use client";

import * as Sentry from "@sentry/nextjs";
import { useEffect } from "react";

export default function ErrorPage({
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
    <main id="main" className="pivot-page error-page">
      <h1>화면을 불러오지 못했습니다.</h1>
      <p>잠시 후 다시 시도해 주세요.</p>
      <div className="empty-actions">
        <button className="button primary" type="button" onClick={reset}>
          다시 시도
        </button>
        <a className="button quiet" href="/">
          처음으로
        </a>
      </div>
    </main>
  );
}
