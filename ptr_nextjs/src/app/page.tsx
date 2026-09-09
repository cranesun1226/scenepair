import { GrowthDiagram } from "@/components/growth-diagram";
import { SubmitForm } from "@/components/submit-form";

export default function Home() {
  return <main id="main" className="wrap landing">
    <section className="hero" aria-labelledby="hero-title">
      <div className="hero-top"><div><h1 id="hero-title">Just send us<br />your URL.<br />We find your users.</h1>
        <p className="hero-description">좋은 제품이 더 많은 사용자에게 닿을 수 있도록,<br className="desktop-break" /> 포투런은 운영팀이 직접 검토하여 Growth Grant 대상으로<br className="desktop-break" /> 선정하고, 실제 사용자를 연결합니다.</p>
      </div><GrowthDiagram /></div>
      <SubmitForm />
    </section>
    <section className="steps" id="how-it-works" aria-label="Porturun 이용 방법">
      <article><span className="step-number">01</span><h2>Submit</h2><p>제품 URL을 제출하세요.</p></article>
      <article><span className="step-number">02</span><h2>Select</h2><p>운영팀이 직접 검토하여<br />Growth Grant 대상을 선정합니다.</p></article>
      <article><span className="step-number">03</span><h2>Grow</h2><p>실제 사용자를 연결하고,<br />성장 실험을 진행합니다.</p></article>
    </section>
  </main>;
}
