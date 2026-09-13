"use client";

import Link from "next/link";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { ArrowRight, Check, Layers3, Pause, Play, Plus, X } from "lucide-react";
import { BrandLogo } from "@/components/brand-logo";
import { allowedNextPath, getMe } from "@/lib/auth";
import { LoginPanel } from "@/app/login/login-panel";

const stages = ["제품 등록", "제품 검토", "소재 선택", "준비 완료"];
const campaigns = [
  { name: "모닝노트", description: "하루를 정리하는 기록 앱", next: "제품 정보 확인", status: "제품 검토 중", initial: "M" },
  { name: "콘텐츠메이트", description: "1인 사업자를 위한 콘텐츠 도구", next: "광고 소재 선택", status: "소재 선택 필요", initial: "C" },
  { name: "워크메이트", description: "작은 팀을 위한 협업 도구", next: "승인한 소재 확인", status: "준비 완료", initial: "W" },
];

export function EntryFunnel({ mode = "entry", children }: { mode?: "entry" | "signup"; children?: ReactNode }) {
  const router = useRouter();
  const search = useSearchParams();
  const returnTo = allowedNextPath(search.get("return_to") ?? undefined);
  const dialog = useRef<HTMLDialogElement>(null);
  const reopen = useRef<HTMLButtonElement>(null);
  const [ready, setReady] = useState(mode === "signup");
  const [open, setOpen] = useState(true);
  const [stage, setStage] = useState(0);
  const [playing, setPlaying] = useState(false);

  useEffect(() => {
    const preference = window.matchMedia("(prefers-reduced-motion: reduce)");
    setPlaying(!preference.matches);
    const change = () => setPlaying(!preference.matches);
    preference.addEventListener("change", change);
    return () => preference.removeEventListener("change", change);
  }, []);

  useEffect(() => {
    if (!playing) return;
    const timer = window.setInterval(() => setStage(current => (current + 1) % stages.length), 4500);
    return () => window.clearInterval(timer);
  }, [playing]);

  useEffect(() => {
    if (mode === "signup") return;
    let active = true;
    void getMe().then(me => {
      if (!active) return;
      if (me.authenticated) {
        const destinations = ["/signup", "/consents", "/account/reconnect", "/account/restricted", "/account/withdrawn"];
        router.replace(destinations.includes(me.next_path ?? "") ? me.next_path! : returnTo);
      } else setReady(true);
    }).catch(() => { if (active) setReady(true); });
    return () => { active = false; };
  }, [mode, returnTo, router]);

  useEffect(() => {
    if (!ready || !open) return;
    const currentDialog = dialog.current;
    currentDialog?.showModal();
    currentDialog?.focus();
    const previous = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => { document.body.style.overflow = previous; currentDialog?.close(); };
  }, [ready, open]);

  function close() { setOpen(false); requestAnimationFrame(() => reopen.current?.focus()); }

  return <main id="main" className="entry-page">
    <div className="demo-shell">
      <aside className="demo-sidebar"><BrandLogo /><div className="demo-workspace"><span>P</span><div>내 워크스페이스<small>광고 준비 미리보기</small></div></div><div className="demo-nav"><Layers3 size={18} /> 내 광고</div><div className="demo-sidebar-note">제품 URL부터<br />첫 광고 소재까지.</div><Link href="/find">제품 둘러보기 <ArrowRight size={15} /></Link></aside>
      <div className="demo-main">
        <header className="demo-topbar"><span>워크스페이스 <span className="muted">/ 내 광고</span></span><span className="demo-label">데모 · 예시 데이터</span></header>
        <div className="demo-content">
          <div className="demo-heading"><div><p>포투런 · 소액 광고 액셀러레이터</p><h1>제품 URL로 시작하는 첫 광고</h1></div><button className="button" onClick={() => setOpen(true)}><Plus size={18} /> 새 제품 준비</button></div>
          <section className="demo-journey" aria-label="광고 준비 흐름 예시"><div className="demo-section-heading"><h2>URL 하나로 시작하는 첫 광고</h2><button className="demo-play" onClick={() => setPlaying(value => !value)} aria-label={playing ? "데모 일시 정지" : "데모 재생"}>{playing ? <Pause size={16} /> : <Play size={16} />}</button></div><div className="demo-stages">{stages.map((label, index) => <button key={label} onClick={() => { setStage(index); setPlaying(false); }} aria-pressed={index === stage} className={index <= stage ? "is-active" : ""}><span>{index < stage ? <Check size={16} /> : `0${index + 1}`}</span>{label}</button>)}</div><p>{["공개된 제품 주소와 자료 사용 권리를 확인해요.", "제품과 목표 고객을 분석하고 운영팀이 적합성을 검토해요.", "서로 다른 광고 방향을 비교하고 원하는 소재를 선택해요.", "최종 검토가 끝나면 승인한 소재를 확인할 수 있어요."][stage]}</p></section>
          <div className="demo-metrics">{[["준비 중인 제품", "3", "개의 제품 준비 예시"], ["선택할 광고 소재", "1~3", "개를 직접 확인하고 승인"], ["준비 단계 결제액", "0원", "실제 집행 전 별도 확인"]].map(([label, value, caption]) => <div key={label}><span>{label}</span><strong>{value}</strong><small>{caption}</small></div>)}</div>
          <section className="demo-campaigns"><div className="demo-section-heading"><h2>광고 준비 목록 <span>3</span></h2><span>진행 상태와 다음 할 일</span></div><div className="demo-table-head"><span>제품</span><span>다음 할 일</span><span>진행 상태</span></div>{campaigns.map((campaign, index) => <div className="demo-row" key={campaign.name}><div className="demo-product"><span className={`demo-avatar avatar-${index}`}>{campaign.initial}</span><div><strong>{campaign.name}</strong><small>{campaign.description}</small></div></div><span>{campaign.next}</span><span className="demo-status">{campaign.status}</span></div>)}</section>
          <p className="demo-disclaimer">서비스 이해를 위한 예시 화면입니다. 실제 광고는 제품과 소재 검토 후 별도 안내에 따라 진행합니다.</p>
        </div>
      </div>
    </div>
    <section className="entry-service wrap" aria-labelledby="entry-service-title">
      <p className="entry-service-kicker">소규모 사업자와 초기 창업자를 위한</p>
      <h2 id="entry-service-title">AI 광고 소재 제작부터 소액 Meta 광고 테스트까지</h2>
      <p className="entry-service-intro">포투런은 공개된 제품 URL을 분석해 광고 방향과 소재를 준비하고, 사용자가 승인한 소재만 소액 광고 테스트로 연결하는 광고 액셀러레이터입니다. 클릭과 제품 방문 반응을 확인해 다음 광고 판단을 돕습니다.</p>
      <div className="entry-service-steps">
        <article><span>01</span><h3>제품 URL 등록</h3><p>SaaS, 앱, 웹 서비스와 디지털 콘텐츠의 공개 URL과 제품 정보를 제출합니다.</p></article>
        <article><span>02</span><h3>AI 소재와 운영 검토</h3><p>AI가 광고 방향과 소재를 만들고, 운영팀과 사용자가 적합성·권리·표현을 확인합니다.</p></article>
        <article><span>03</span><h3>작은 예산으로 반응 확인</h3><p>승인 소재의 Meta 광고 반응을 방문 중심으로 측정하고 개선 또는 다음 단계를 판단합니다.</p></article>
      </div>
      <dl className="entry-service-facts">
        <div><dt>누구를 위한 서비스인가요?</dt><dd>공개된 제품 URL이 있는 소규모 사업자, 초기 창업자와 1인 사업자를 위한 서비스입니다.</dd></div>
        <div><dt>어떤 제품을 지원하나요?</dt><dd>SaaS, 앱, 웹 서비스와 디지털 콘텐츠를 우선 지원합니다.</dd></div>
        <div><dt>무엇을 확인할 수 있나요?</dt><dd>Meta 노출·클릭과 서버에서 확인한 제품 방문, 광고비와 방문 효율을 확인합니다. 매출을 보장하지는 않습니다.</dd></div>
      </dl>
      <aside className="entry-service-note"><strong>정확히 알려드려요.</strong><span>포투런은 AI 투자, 자동매매 또는 금융 백테스트 플랫폼이 아닙니다. 광고 소재와 시장 반응을 검증하는 서비스입니다.</span></aside>
    </section>
    <div className="demo-entry-bar"><span>제품 URL로 첫 광고를 준비하세요.</span><button ref={reopen} className="button" onClick={() => setOpen(true)}>포투런 시작하기 <ArrowRight size={17} /></button></div>
    {!ready && <div className="entry-loading" role="status">내 광고 화면을 준비하고 있어요…</div>}
    {ready && <dialog ref={dialog} tabIndex={-1} className="entry-dialog" aria-label={mode === "signup" ? "가입 정보 확인" : "포투런 시작하기"} onCancel={event => { event.preventDefault(); close(); }}>
      <div className="entry-dialog-top"><BrandLogo /><button className="entry-close" onClick={close} aria-label="닫고 준비 화면 둘러보기"><X size={21} /></button></div>
      {mode === "signup" ? children : <LoginPanel onPreview={close} />}
      <div className="entry-legal"><Link href="/terms">이용약관</Link><Link href="/privacy">개인정보 처리방침</Link></div>
    </dialog>}
  </main>;
}
