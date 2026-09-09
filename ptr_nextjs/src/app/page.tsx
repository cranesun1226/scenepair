import Image from "next/image";
import Link from "next/link";
import { ArrowUpRight } from "lucide-react";
import { SubmitForm } from "@/components/submit-form";

const steps = [
  { title: "URL을 남겨주세요", description: "지금 만든 제품의 URL을 제출해주세요. 가입 없이 누구나, 무료로 제출할 수 있어요." },
  { title: "제품을 살펴볼게요", description: "포투런의 운영팀이 직접 제품을 살펴보고, 성장 실험을 함께할 제품을 선정해요." },
  { title: "사용자와 연결해요", description: "선정된 제품은 필요로 하는 사용자에게 성장 실험을 통해 소개돼요." },
];

export default function Home() {
  return <main id="main" className="landing">
    <section className="hero wrap" aria-labelledby="hero-title">
      <div className="hero-copy">
        <h1 id="hero-title">당신의 제품에,<br /><span className="highlight">첫 번째 연결을.</span></h1>
        <p className="hero-description">제품을 만드는 건 당신이.<br />필요한 사람을 찾는 건 포투런이 함께할게요.</p>
        <SubmitForm />
      </div>
      <div className="hero-art"><Image src="/images/connection.webp" alt="라임색과 은색 고리가 맞물려 제품과 사람의 연결을 표현한 조형물" width={1024} height={1024} sizes="(max-width: 767px) 90vw, 48vw" priority /></div>
      <p className="hero-discovery">나에게 맞는 제품을 찾고 있나요? <Link href="/find">제품 찾기 <ArrowUpRight aria-hidden="true" /></Link></p>
    </section>
    <section className="how-it-works wrap" id="how-it-works" aria-labelledby="how-title">
      <h2 id="how-title">좋은 제품이,<br />발견될 수 있도록.</h2>
      <div className="steps">{steps.map((step, index) => <article key={step.title}><span className="step-number">0{index + 1}</span><h3>{step.title}</h3><p>{step.description}</p></article>)}</div>
    </section>
    <section className="discovery-band" aria-labelledby="discovery-title"><div className="wrap discovery-inner">
      <h2 id="discovery-title">이번엔, 당신에게<br />필요한 제품을 만나보세요.</h2>
      <div><p>어떤 일을 하고, 무엇이 필요한지.<br />두 가지 답변으로 시작하는 제품 발견.</p><Link href="/find" className="button">내게 맞는 제품 찾기 <ArrowUpRight aria-hidden="true" /></Link></div>
    </div></section>
  </main>;
}
