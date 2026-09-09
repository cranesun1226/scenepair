import { SubmitForm } from "@/components/submit-form";

export default function Home() {
  return <main id="main" className="wrap landing">
    <section className="hero" aria-labelledby="hero-title">
      <h1 id="hero-title">만든 제품을,<br />필요한 사람에게.</h1>
      <p className="hero-description">제품 주소를 남겨주세요. 검토 후 필요한 사용자에게 소개해요.</p>
      <SubmitForm />
    </section>
    <section className="how-it-works" id="how-it-works" aria-labelledby="how-title">
      <h2 id="how-title">이용 방법</h2>
      <div className="steps">
        <article><span className="step-number">01</span><h3>제출</h3><p>제품 주소를 남겨주세요.</p></article>
        <article><span className="step-number">02</span><h3>검토</h3><p>운영팀이 제품을 살펴봐요.</p></article>
        <article><span className="step-number">03</span><h3>연결</h3><p>선정된 제품을 사용자에게 소개해요.</p></article>
      </div>
    </section>
  </main>;
}
