import { legalContent } from "@/lib/legal";
import { MainFooter } from "./main-footer";
export function LegalDocument({ document }: { document: "terms" | "privacy" }) {
  const doc = legalContent.documents[document];
  return (
    <>
      <main id="main" className="document-page">
        <h1>{doc.title}</h1>
        <p className="small-muted">
          시행 {doc.effective_at} · 버전 {doc.version}
        </p>
        {doc.sections.map((section) => (
          <section key={section.title}>
            <h2>{section.title}</h2>
            {section.paragraphs.map((paragraph) => (
              <p key={paragraph}>{paragraph}</p>
            ))}
          </section>
        ))}
        {document === "privacy" ? (
          <>
            <h2>처리 업체와 국외이전</h2>
            {legalContent.processors.length ? (
              legalContent.processors.map(
                (p: {
                  name: string;
                  role: string;
                  country: string;
                  items: string;
                  purpose: string;
                  retention: string;
                  basis: string;
                  contact: string;
                  transfer_time: string;
                  transfer_method: string;
                  refusal: string;
                }) => (
                  <section key={p.name}>
                    <h3>{p.name}</h3>
                    <p>
                      {p.role} · {p.country} · {p.contact}
                    </p>
                    <p>
                      항목: {p.items} · 목적: {p.purpose}
                    </p>
                    <p>
                      시기: {p.transfer_time} · 방법: {p.transfer_method}
                    </p>
                    <p>
                      보유기간: {p.retention} · 근거: {p.basis}
                    </p>
                    <p>거부 방법과 영향: {p.refusal}</p>
                  </section>
                ),
              )
            ) : (
              <p>
                실제 인증·결제·호스팅·메일 처리 업체와 이전 조건은 출시 검토 중입니다. 검증된 처리
                목록과 근거가 공개되기 전에는 실결제와 선택적 이용 분석을 활성화하지 않습니다.
              </p>
            )}
            <p>
              <a href="https://policies.google.com/privacy" target="_blank" rel="noreferrer">
                Google 개인정보처리방침
              </a>{" "}
              ·{" "}
              <a href="https://myaccount.google.com/permissions" target="_blank" rel="noreferrer">
                Google 연결 권한 철회
              </a>{" "}
              ·{" "}
              <a href="https://www.kakao.com/policy/privacy" target="_blank" rel="noreferrer">
                카카오 개인정보처리방침
              </a>
            </p>
          </>
        ) : (
          <p>
            YouTube API 서비스를 이용하는 기능에는{" "}
            <a href="https://www.youtube.com/t/terms" target="_blank" rel="noreferrer">
              YouTube 이용약관
            </a>
            이 적용됩니다.
          </p>
        )}
        <p>
          <a href="/pricing">상품·환불 안내</a> ·{" "}
          <a href={document === "terms" ? "/privacy" : "/terms"}>
            {document === "terms" ? "개인정보처리방침" : "이용약관"}
          </a>
        </p>
        <a className="button quiet" href="/">
          돌아가기
        </a>
      </main>
      <MainFooter />
    </>
  );
}
