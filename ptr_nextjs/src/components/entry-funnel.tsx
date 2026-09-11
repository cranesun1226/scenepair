"use client";

import Link from "next/link";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { useRouter } from "next/navigation";
import { ArrowRight, ArrowLeft, BarChart3, Check, Layers3, Pause, Play, Plus, X } from "lucide-react";
import { BrandLogo } from "@/components/brand-logo";
import { getMe } from "@/lib/auth";
import { LoginPanel } from "@/app/login/login-panel";

const stages = ["제품 등록", "광고 준비", "광고 운영", "성과 확인"];
const campaigns = [
  { name: "모닝노트", description: "하루를 정리하는 기록 앱", channel: "Instagram · Facebook", initial: "M" },
  { name: "그린바스켓", description: "일상에 가까운 친환경 생활용품", channel: "Instagram", initial: "G" },
  { name: "워크메이트", description: "작은 팀을 위한 협업 도구", channel: "Facebook", initial: "W" },
];

export function EntryFunnel({ initialStep = "welcome", children }: { initialStep?: "welcome" | "login" | "signup"; children?: ReactNode }) {
  const router = useRouter();
  const dialog = useRef<HTMLDialogElement>(null);
  const reopen = useRef<HTMLButtonElement>(null);
  const [step, setStep] = useState(initialStep);
  const [ready, setReady] = useState(initialStep !== "welcome");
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
    if (initialStep !== "welcome") return;
    let active = true;
    void getMe().then(me => {
      if (!active) return;
      if (me.authenticated) {
        const destinations = ["/signup", "/consents", "/account/reconnect", "/account/restricted", "/account/withdrawn"];
        router.replace(destinations.includes(me.next_path ?? "") ? me.next_path! : "/advertiser");
      } else setReady(true);
    }).catch(() => { if (active) setReady(true); });
    return () => { active = false; };
  }, [initialStep, router]);

  useEffect(() => {
    if (!ready || !open) return;
    const currentDialog = dialog.current;
    currentDialog?.showModal();
    currentDialog?.focus();
    const previous = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => { document.body.style.overflow = previous; currentDialog?.close(); };
  }, [ready, open]);

  useEffect(() => {
    if (open && ready) dialog.current?.focus();
  }, [step, open, ready]);

  function close() { setOpen(false); requestAnimationFrame(() => reopen.current?.focus()); }

  return <main id="main" className="entry-page">
    <div className="demo-shell">
      <aside className="demo-sidebar"><BrandLogo /><div className="demo-workspace"><span>P</span><div>내 워크스페이스<small>광고 관리 미리보기</small></div></div><div className="demo-nav"><Layers3 size={18} /> 내 광고</div><div className="demo-sidebar-note">제품의 시작부터<br />다음 성장까지, 한곳에서.</div><Link href="/find">제품 둘러보기 <ArrowRight size={15} /></Link></aside>
      <div className="demo-main">
        <header className="demo-topbar"><span>워크스페이스 <span className="muted">/ 내 광고</span></span><span className="demo-label">데모 · 예시 데이터</span></header>
        <div className="demo-content">
          <div className="demo-heading"><div><p>한눈에 보는 나의 광고</p><h1>내 광고</h1></div><button className="button" onClick={() => { setStep("welcome"); setOpen(true); }}><Plus size={18} /> 제품 등록</button></div>
          <section className="demo-journey" aria-label="광고 운영 흐름 예시"><div className="demo-section-heading"><h2>제품 하나로 시작하는 광고 운영</h2><button className="demo-play" onClick={() => setPlaying(value => !value)} aria-label={playing ? "데모 일시 정지" : "데모 재생"}>{playing ? <Pause size={16} /> : <Play size={16} />}</button></div><div className="demo-stages">{stages.map((label, index) => <button key={label} onClick={() => { setStage(index); setPlaying(false); }} aria-pressed={index === stage} className={index <= stage ? "is-active" : ""}><span>{index < stage ? <Check size={16} /> : `0${index + 1}`}</span>{label}</button>)}</div><p>{["제품 URL을 등록하면 광고 준비가 시작돼요.", "제품을 검토하고 광고 소재와 캠페인을 준비해요.", "연결된 캠페인의 운영 현황을 한곳에서 확인해요.", "광고 성과를 확인하고 다음 실험을 준비해요."][stage]}</p></section>
          <div className="demo-metrics">{[["운영 중인 캠페인", "3", "개의 성장 실험"], ["광고 노출", "24,830", "회 잠재 고객과의 만남"], ["광고 클릭", "642", "회 제품에 대한 관심"]].map(([label, value, caption]) => <div key={label}><span>{label}</span><strong>{value}</strong><small>{caption}</small></div>)}</div>
          <section className="demo-campaigns"><div className="demo-section-heading"><h2>통합 관리 캠페인 <span>3</span></h2><span>전체 캠페인</span></div><div className="demo-table-head"><span>제품 / 캠페인</span><span>연결 매체</span><span>진행 상태</span><span>성과</span></div>{campaigns.map((campaign, index) => <div className="demo-row" key={campaign.name}><div className="demo-product"><span className={`demo-avatar avatar-${index}`}>{campaign.initial}</span><div><strong>{campaign.name}</strong><small>{campaign.description}</small></div></div><span>{campaign.channel}</span><span className="demo-status">{index === 0 ? stages[stage] : index === 1 ? "광고 운영" : "광고 준비"}</span><BarChart3 size={20} /></div>)}</section>
          <p className="demo-disclaimer">이 화면의 제품, 캠페인 및 성과 수치는 서비스 이해를 위한 가상 예시입니다.</p>
        </div>
      </div>
    </div>
    <div className="demo-entry-bar"><span>흩어진 광고를 한곳에서 관리하세요.</span><button ref={reopen} className="button" onClick={() => setOpen(true)}>포투런 시작하기 <ArrowRight size={17} /></button></div>
    {!ready && <div className="entry-loading" role="status">내 광고 화면을 준비하고 있어요…</div>}
    {ready && <dialog ref={dialog} tabIndex={-1} className="entry-dialog" aria-label={step === "signup" ? "가입 정보 확인" : step === "login" ? "가입 및 로그인" : "포투런 시작하기"} onCancel={event => { event.preventDefault(); close(); }}>
      <div className="entry-dialog-top"><BrandLogo /><button className="entry-close" onClick={close} aria-label="닫고 데모 둘러보기"><X size={21} /></button></div>
      <ol className="entry-progress" aria-label="가입 진행 단계">{["시작 안내", "카카오 인증", "가입 정보"].map((label, index) => <li key={label} aria-current={index === (step === "welcome" ? 0 : step === "login" ? 1 : 2) ? "step" : undefined}><span>0{index + 1}</span>{label}</li>)}</ol>
      {step === "welcome" ? <div className="entry-welcome"><h2>광고의 시작부터 성과까지,<br /><span>한곳에서 관리하세요.</span></h2><p>제품 등록, 광고 운영, 성과 확인을 포투런에서.</p><div className="entry-promotion"><span>포투런 시작 프로모션</span><strong>광고비 <em>10,000</em>원 지원</strong><p>첫 광고를 시작할 때, 부담은 조금 더 가볍게.</p></div><button className="button entry-primary" onClick={() => setStep("login")}>가입하고 광고 시작하기 <ArrowRight size={18} /></button><p className="entry-existing">이미 계정이 있나요? <button onClick={() => setStep("login")}>로그인</button></p><button className="entry-preview" onClick={close}>먼저 광고 관리 화면 둘러보기</button></div> : step === "login" ? <><button className="entry-back" onClick={() => setStep("welcome")}><ArrowLeft size={15} /> 시작 안내</button><LoginPanel /></> : children}
      <div className="entry-legal"><Link href="/terms">이용약관</Link><Link href="/privacy">개인정보 처리방침</Link></div>
    </dialog>}
  </main>;
}
