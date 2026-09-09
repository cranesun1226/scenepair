"use client";
export default function ErrorPage({ reset }: { reset: () => void }) { return <main id="main" className="wrap inner-page"><h1 className="page-title">잠시 연결이 끊겼어요.</h1><p className="page-intro">잠시 후 다시 시도해주세요.</p><button className="button" onClick={reset}>다시 시도하기</button></main>; }
