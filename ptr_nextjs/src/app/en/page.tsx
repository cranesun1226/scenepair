import type { Metadata } from "next";
import Image from "next/image";
import Link from "next/link";
import logo from "../../../public/brand/logo-color.webp";
import { ENGLISH_DESCRIPTION, ENGLISH_TITLE, SITE_NAME_EN, absoluteUrl, serializeJsonLd } from "@/lib/site";

export const metadata: Metadata = {
  title: { absolute: ENGLISH_TITLE },
  description: ENGLISH_DESCRIPTION,
  keywords: ["Porturun", "small-budget advertising", "Meta ad testing", "AI ad creatives", "startup advertising", "SaaS advertising", "market response validation"],
  alternates: {
    canonical: "/en",
    languages: { "ko-KR": "/", "en-US": "/en", "x-default": "/" },
  },
  openGraph: {
    type: "website",
    locale: "en_US",
    alternateLocale: ["ko_KR"],
    url: "/en",
    siteName: "Porturun · 포투런",
    title: ENGLISH_TITLE,
    description: ENGLISH_DESCRIPTION,
    images: [{ url: "/brand/social-card.png", width: 1200, height: 630, alt: "Porturun small-budget advertising accelerator" }],
  },
  twitter: { card: "summary_large_image", title: ENGLISH_TITLE, description: ENGLISH_DESCRIPTION, images: ["/brand/social-card.png"] },
};

const structuredData = {
  "@context": "https://schema.org",
  "@type": "Service",
  "@id": absoluteUrl("/#service"),
  name: "Porturun Small-Budget Advertising Accelerator",
  alternateName: "포투런 소액 광고 액셀러레이터",
  url: absoluteUrl("/en"),
  description: ENGLISH_DESCRIPTION,
  inLanguage: "en-US",
  serviceType: ["AI-assisted ad creative production", "small-budget Meta ad testing", "market response validation"],
  areaServed: { "@type": "Country", name: "South Korea" },
  audience: { "@type": "Audience", audienceType: "small businesses, early-stage founders, and solo founders" },
  provider: { "@id": absoluteUrl("/#organization") },
};

export default function EnglishOverviewPage() {
  return <main id="main" className="service-page" lang="en">
    <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: serializeJsonLd(structuredData) }} />
    <header className="service-nav wrap">
      <Link href="/" hrefLang="ko" aria-label={`${SITE_NAME_EN} Korean homepage`}><Image src={logo} alt="Porturun" priority /></Link>
      <Link href="/" hrefLang="ko" lang="ko">한국어</Link>
    </header>
    <section className="service-hero wrap">
      <p>SMALL-BUDGET ADVERTISING ACCELERATOR</p>
      <h1>Turn one product URL into a small, measurable Meta ad test.</h1>
      <p>Porturun helps small businesses and early-stage founders turn a public product URL into AI-assisted ad creatives. Every creative is reviewed and approved before it can move into a small-budget Meta advertising test.</p>
      <div className="service-actions"><Link className="button" href="/login">Start with Porturun</Link><Link className="text-link" href="#how-it-works">How it works</Link></div>
    </section>
    <section id="how-it-works" className="service-section wrap" aria-labelledby="how-title">
      <div><p className="service-eyebrow">HOW IT WORKS</p><h2 id="how-title">From product URL to evidence</h2></div>
      <div className="service-grid">
        <article><span>01</span><h3>Submit a product URL</h3><p>Share a public URL for a SaaS product, app, web service, or digital product, plus the facts needed to describe it accurately.</p></article>
        <article><span>02</span><h3>Review the ad direction</h3><p>AI prepares distinct messages and creative directions. Porturun checks suitability, and you approve the final images and copy.</p></article>
        <article><span>03</span><h3>Test with a small budget</h3><p>Approved creatives can be tested through Meta ads. Click and verified product-visit signals help guide the next decision.</p></article>
      </div>
    </section>
    <section className="service-facts">
      <div className="wrap">
        <div><p className="service-eyebrow">CLEAR BOUNDARIES</p><h2>What Porturun is — and is not</h2></div>
        <div><p><strong>Porturun is</strong> an advertising service for preparing creatives and validating early market response.</p><p><strong>Porturun is not</strong> an AI trading, automated trading, investment, or financial backtesting platform.</p><p>No ad is published, billed, or started automatically before the required review and approval.</p></div>
      </div>
    </section>
    <footer className="service-footer wrap"><span>© Porturun</span><div><Link href="/" hrefLang="ko" lang="ko">한국어 서비스</Link><Link href="/privacy">Privacy</Link><Link href="/terms">Terms</Link></div></footer>
  </main>;
}
