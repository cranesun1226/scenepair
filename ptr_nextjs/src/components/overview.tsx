"use client";

import type { Channel } from "@/lib/creator-api";
import type { Campaign, NextAction, Offer } from "@/lib/matching-api";

type Step = { title: string; description: string; done: boolean; doneLabel: string; actionLabel: string; onAction: () => void };
type Stat = { value: string; label: string; caption: string; onOpen?: () => void };
type Task = { id: string; title: string; detail: string };

function nextActionOf(item: Campaign | Offer): NextAction {
  return item.next_action;
}

function OverviewHero({ hint, title, description, steps, allDoneNote }: { hint: string; title: string; description: string; steps: Step[]; allDoneNote: string }) {
  const allDone = steps.every(step => step.done);
  if (allDone) return <section className="hero-card hero-card--done" aria-label={title}>
    <p className="hero-card-hint">{hint}</p>
    <h2>{title}</h2>
    <p className="hero-done-note">{allDoneNote}</p>
  </section>;
  return <section className="hero-card" aria-label={title}>
    <p className="hero-card-hint">{hint}</p>
    <h2>{title}</h2>
    <p>{description}</p>
    <ol className="hero-steps">
      {steps.map((step, index) => <li key={step.title} className={step.done ? "hero-step done" : "hero-step"}>
        <div className="hero-step-top"><span className="hero-step-num" aria-hidden="true">{step.done ? "✓" : index + 1}</span><h3>{step.title}</h3></div>
        <p>{step.done ? step.doneLabel : step.description}</p>
        <div className="hero-step-action">
          {step.done
            ? <span className="status-badge tone-success">완료</span>
            : <button type="button" className="button primary" onClick={step.onAction}>{step.actionLabel}</button>}
        </div>
      </li>)}
    </ol>
  </section>;
}

function OverviewStats({ stats }: { stats: Stat[] }) {
  return <ul className="stat-grid" aria-label="협업 현황">
    {stats.map(stat => <li key={stat.label}>
      {stat.onOpen
        ? <button type="button" className="stat-card" onClick={stat.onOpen}><strong>{stat.value}</strong><span>{stat.label}</span><small>{stat.caption}</small></button>
        : <div className="stat-card"><strong>{stat.value}</strong><span>{stat.label}</span><small>{stat.caption}</small></div>}
    </li>)}
  </ul>;
}

function OverviewTasks({ tasks, onOpen, empty }: { tasks: Task[]; onOpen: (id: string) => void; empty: string }) {
  return <section className="action-list-card" aria-label="바로 처리하기">
    <h3>바로 처리하기</h3>
    {tasks.length ? <ul className="action-list">
      {tasks.map(task => <li key={task.id}>
        <button type="button" className="action-item" onClick={() => onOpen(task.id)}>
          <span className="action-item-copy"><strong>{task.title}</strong><small>{task.detail}</small></span>
          <span className="action-item-go">열기 →</span>
        </button>
      </li>)}
    </ul> : <p className="action-empty">{empty}</p>}
  </section>;
}

const TERMINAL_OFFER = ["DECLINED", "WITHDRAWN", "EXPIRED"];
const TERMINAL_CAMPAIGN = ["CLOSED", "COMPLETED"];

function businessTasks(campaigns: Campaign[], offers: Offer[]): Task[] {
  const mine = [
    ...campaigns.filter(campaign => nextActionOf(campaign).actor === "business" && !TERMINAL_CAMPAIGN.includes(campaign.status))
      .map(campaign => ({ id: `campaign:${campaign.id}`, title: campaign.title || campaign.brand || "작성 중인 의뢰", detail: campaign.next_action.label })),
    ...offers.filter(offer => nextActionOf(offer).actor === "business" && !TERMINAL_OFFER.includes(offer.status))
      .map(offer => ({ id: `offer:${offer.id}`, title: offer.channel_title, detail: `${offer.campaign.title || offer.campaign.brand} · ${offer.next_action.label}` })),
  ];
  return mine.slice(0, 4);
}

export function BusinessOverview({ campaigns, offers, unread, verified, onWorkspace, onOpenThread, onOpenCampaign, onCompose, onDiscover, onRequests, onCompany, onOpenAlerts }: {
  campaigns: Campaign[];
  offers: Offer[];
  unread: number;
  verified: boolean;
  onWorkspace: () => void;
  onOpenThread: (id: string) => void;
  onOpenCampaign: (id: string) => void;
  onCompose: () => void;
  onDiscover: () => void;
  onRequests: () => void;
  onCompany: () => void;
  onOpenAlerts: () => void;
}) {
  const submitted = campaigns.some(campaign => campaign.status !== "DRAFT");
  const activeCampaigns = campaigns.filter(campaign => !TERMINAL_CAMPAIGN.includes(campaign.status)).length;
  const published = campaigns.filter(campaign => campaign.published_at).length;
  const mineTotal = [...campaigns, ...offers].filter(item => nextActionOf(item).actor === "business").length;
  const tasks = businessTasks(campaigns, offers);
  return <>
    <OverviewHero hint="시작 가이드" title="광고 협업 시작하기" description="인증부터 의뢰 접수, 크리에이터 협의까지 순서대로 진행하세요. 각 단계는 언제든 이어서 할 수 있습니다."
      allDoneNote="협업 준비가 끝났습니다. 새 의뢰를 접수하거나 채팅에서 협의를 이어가세요."
      steps={[
        { title: "기업 인증", description: "회사 이메일 또는 인증 자료로 기업을 확인합니다.", done: verified, doneLabel: "기업 인증이 완료되었습니다.", actionLabel: "기업 인증하기", onAction: onCompany },
        { title: "첫 의뢰 접수", description: "예산·일정·산출물 조건으로 매칭 요청을 접수합니다.", done: submitted, doneLabel: "접수된 의뢰가 있습니다.", actionLabel: "새 의뢰 작성", onAction: onCompose },
        { title: "크리에이터와 협의", description: "지원 검토와 직접 제안으로 후보를 찾습니다.", done: offers.length > 0, doneLabel: "진행 중인 제안이 있습니다.", actionLabel: "섭외하기", onAction: onDiscover },
      ]} />
    <OverviewStats stats={[
      { value: String(mineTotal), label: "내 차례", caption: "내가 응답해야 하는 협업", onOpen: onWorkspace },
      { value: String(activeCampaigns), label: "진행 중 의뢰", caption: "종료 제외 · 의뢰에서 확인", onOpen: onRequests },
      { value: String(published), label: "공개 캠페인", caption: "크리에이터에게 공개 중", onOpen: onRequests },
      { value: String(unread), label: "읽지 않은 알림", caption: "알림 패널에서 확인", onOpen: onOpenAlerts },
    ]} />
    <OverviewTasks tasks={tasks} onOpen={id => id.startsWith("campaign:") ? onOpenCampaign(id.slice("campaign:".length)) : onOpenThread(id)} empty="지금 처리할 항목이 없습니다. 새 의뢰를 접수하면 이곳에 표시됩니다." />
  </>;
}

function creatorTasks(offers: Offer[]): Task[] {
  return offers
    .filter(offer => nextActionOf(offer).actor === "creator" && !TERMINAL_OFFER.includes(offer.status))
    .slice(0, 4)
    .map(offer => ({ id: `offer:${offer.id}`, title: offer.campaign.brand, detail: `${offer.status_label} · ${offer.next_action.label}` }));
}

export function CreatorOverview({ offers, channels, unread, onWorkspace, onOpenThread, onMarket, onChannelManage, onOpenAlerts }: {
  offers: Offer[];
  channels: Channel[];
  unread: number;
  onWorkspace: () => void;
  onOpenThread: (id: string) => void;
  onMarket: () => void;
  onChannelManage: () => void;
  onOpenAlerts: () => void;
}) {
  const connected = channels.filter(channel => channel.status === "CONNECTED").length;
  const active = offers.filter(offer => !TERMINAL_OFFER.includes(offer.status)).length;
  const negotiating = offers.some(offer => ["INTERESTED", "SELECTED", "CONFIRMED"].includes(offer.status));
  const tasks = creatorTasks(offers);
  const mineTotal = offers.filter(offer => nextActionOf(offer).actor === "creator" && !TERMINAL_OFFER.includes(offer.status)).length;
  return <>
    <OverviewHero hint="시작 가이드" title="광고 협업 시작하기" description="채널 연결부터 캠페인 지원, 조건 협의까지 순서대로 진행하세요. 각 단계는 언제든 이어서 할 수 있습니다."
      allDoneNote="협업 준비가 끝났습니다. 새 캠페인을 탐색하거나 채팅에서 협의를 이어가세요."
      steps={[
        { title: "YouTube 채널 연결", description: "분석 데이터로 채널 가치를 증명합니다.", done: connected > 0, doneLabel: "연결된 채널이 있습니다.", actionLabel: "채널 연결하기", onAction: onChannelManage },
        { title: "캠페인 지원", description: "인증 기업의 공개 캠페인에 직접 지원합니다.", done: offers.length > 0, doneLabel: "진행 중인 제안·지원이 있습니다.", actionLabel: "지원하기", onAction: onMarket },
        { title: "채팅에서 조건 협의", description: "보수·일정·산출물을 직접 조율합니다.", done: negotiating, doneLabel: "협의 중인 제안이 있습니다.", actionLabel: "채팅 열기", onAction: onWorkspace },
      ]} />
    <OverviewStats stats={[
      { value: String(mineTotal), label: "내 차례", caption: "내가 응답해야 하는 제안", onOpen: onWorkspace },
      { value: String(active), label: "진행 중 제안", caption: "종료·거절 제외 · 채팅에서 확인", onOpen: onWorkspace },
      { value: String(connected), label: "연결된 채널", caption: "채널 탭에서 관리", onOpen: onChannelManage },
      { value: String(unread), label: "읽지 않은 알림", caption: "알림 패널에서 확인", onOpen: onOpenAlerts },
    ]} />
    <OverviewTasks tasks={tasks} onOpen={onOpenThread} empty="지금 처리할 항목이 없습니다. 새 제안이 도착하면 이곳에 표시됩니다." />
  </>;
}
