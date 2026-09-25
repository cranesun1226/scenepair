"use client";

import { useEffect, useRef, useState } from "react";
import { createSkipFirstRun } from "@/lib/skip-first-run";
import { number } from "@/lib/creator-api";
import type { Campaign, Offer } from "@/lib/matching-api";
import { feeRangeLabel } from "@/lib/matching-options";
import { creatorFeeSummary } from "./matching-shared";
import { offerStage } from "@/lib/thread-format";
import { ConsultationRoom } from "./collaboration-workspace";
import { Badge, CAMPAIGN_TONES, EmptyState, SectionHeader } from "./ui";

const PUBLISH_HIDDEN = ["DRAFT", "NEEDS_INFO", "AGREED", "CLOSED", "COMPLETED"];
const CLOSE_HIDDEN = ["AGREED", "CLOSED", "COMPLETED"];
/** 종료 그룹으로 접어 두는 의뢰 상태. 목록 하단에 모아 둔다. */
const DONE_CAMPAIGN_STATUSES = ["AGREED", "CLOSED", "COMPLETED"];
const APPLICANT_PAGE_SIZE = 20;

function defaultRequestId(campaigns: Campaign[]) {
  return campaigns.find(campaign => !DONE_CAMPAIGN_STATUSES.includes(campaign.status))?.id || campaigns[0]?.id || "";
}

function counts(offers: Offer[], campaignId: string) {
  const related = offers.filter(offer => offer.campaign.id === campaignId);
  return {
    applied: related.filter(offer => offer.status === "APPLIED").length,
    proposed: related.filter(offer => offer.status === "SENT" && offer.source === "BUSINESS_SOURCED").length,
    talking: related.filter(offer => ["INTERESTED", "SELECTED", "CONFIRMED"].includes(offer.status)).length,
  };
}

function ApplicantList({ campaignId, offers, onOpenThread }: { campaignId: string; offers: Offer[]; onOpenThread: (id: string) => void }) {
  const [visible, setVisible] = useState(APPLICANT_PAGE_SIZE);
  useEffect(() => setVisible(APPLICANT_PAGE_SIZE), [campaignId]);
  const related = offers
    .filter(offer => offer.campaign.id === campaignId)
    .sort((a, b) => new Date(b.updated_at).getTime() - new Date(a.updated_at).getTime());
  if (!related.length) return <p className="small-muted">아직 지원·제안 내역이 없습니다.</p>;
  const shown = related.slice(0, visible);
  return <div className="request-applicants"><h4>지원·제안 {related.length}건</h4>
    <ul className="action-list">{shown.map(offer => {
      const stage = offerStage(offer.status);
      const fee = creatorFeeSummary(offer) || feeRangeLabel(offer.proposed_fee_min, offer.proposed_fee_max);
      return <li key={offer.id}><button type="button" className="action-item" onClick={() => onOpenThread(`offer:${offer.id}`)}>
        <span className="action-item-copy"><strong>{offer.channel_title}</strong><small>{stage?.label || offer.status_label}{fee ? ` · ${fee}` : ""}{offer.room?.unread ? " · 새 메시지" : ""}</small></span>
        <span className="action-item-go">채팅 열기 →</span>
      </button></li>;
    })}</ul>
    {shown.length < related.length ? <div className="form-actions"><button type="button" className="button quiet" onClick={() => setVisible(previous => previous + APPLICANT_PAGE_SIZE)}>더 보기 ({shown.length}/{related.length})</button></div> : null}
  </div>;
}

/** 광고주의 의뢰 목록. 지원 현황·공개·상담을 의뢰 단위로 관리한다. */
export function BusinessRequests({ campaigns, offers, csrf, onChanged, onNew, onEdit, onClose, onPublish, onOpenThread, highlightRequestId = "" }: {
  campaigns: Campaign[];
  offers: Offer[];
  csrf: string;
  onChanged: () => Promise<void>;
  onNew: () => void;
  onEdit: (campaign: Campaign) => void;
  onClose: (campaign: Campaign) => void;
  onPublish: (campaign: Campaign, publish: boolean) => void;
  onOpenThread: (id: string) => void;
  highlightRequestId?: string;
}) {
  const sectionRef = useRef<HTMLElement>(null);
  const [shouldToggleScroll] = useState(createSkipFirstRun);
  const [selected, setSelected] = useState(() => typeof window === "undefined" ? "" : new URLSearchParams(window.location.search).get("request") || "");
  const [mobileDetail, setMobileDetail] = useState(() => typeof window !== "undefined" && new URLSearchParams(window.location.search).has("request"));
  const openedFromList = useRef(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!campaigns.some(campaign => campaign.id === selected)) {
      setSelected(defaultRequestId(campaigns));
    }
  }, [campaigns, selected]);

  useEffect(() => {
    const requested = new URLSearchParams(window.location.search).get("request");
    if (requested && !campaigns.some(campaign => campaign.id === requested)) {
      const url = new URL(window.location.href);
      url.searchParams.delete("request");
      window.history.replaceState(null, "", url);
      setMobileDetail(false);
    }
  }, [campaigns]);

  useEffect(() => {
    const syncSelection = () => {
      const requested = new URLSearchParams(window.location.search).get("request");
      if (requested && campaigns.some(campaign => campaign.id === requested)) {
        setSelected(requested);
        setMobileDetail(true);
      } else {
        setSelected(defaultRequestId(campaigns));
        setMobileDetail(false);
      }
      openedFromList.current = false;
    };
    window.addEventListener("popstate", syncSelection);
    return () => window.removeEventListener("popstate", syncSelection);
  }, [campaigns]);

  const consumedHighlight = useRef("");
  useEffect(() => {
    if (!highlightRequestId || highlightRequestId === consumedHighlight.current) return;
    if (campaigns.some(campaign => campaign.id === highlightRequestId)) {
      consumedHighlight.current = highlightRequestId;
      setSelected(highlightRequestId);
      setMobileDetail(true);
    }
  }, [highlightRequestId, campaigns]);

  useEffect(() => {
    // 마운트 때는 탭 전환의 최상단 스크롤을 유지하고 목록·상세 전환 때만 스크롤한다.
    if (!shouldToggleScroll()) return;
    if (window.matchMedia("(max-width: 1199px)").matches) sectionRef.current?.scrollIntoView({ block: "start" });
  }, [mobileDetail, shouldToggleScroll]);

  const current = campaigns.find(campaign => campaign.id === selected) || null;
  const active = campaigns.filter(campaign => !DONE_CAMPAIGN_STATUSES.includes(campaign.status));
  const done = campaigns.filter(campaign => DONE_CAMPAIGN_STATUSES.includes(campaign.status));
  const [doneOpen, setDoneOpen] = useState(false);
  const doneSelected = done.some(campaign => campaign.id === selected);
  // 종료된 의뢰가 선택되면(딥링크 등) 종료 그룹을 펼쳐 선택을 보이게 한다.
  useEffect(() => { if (doneSelected) setDoneOpen(true); }, [doneSelected]);

  function openRequest(id: string) {
    setSelected(id); setMobileDetail(true); setError("");
    const url = new URL(window.location.href);
    if (url.searchParams.get("request") === id) return;
    url.searchParams.set("request", id);
    openedFromList.current = window.matchMedia("(max-width: 1199px)").matches;
    window.history.pushState(null, "", url);
  }

  function showList() {
    setMobileDetail(false);
    if (openedFromList.current) {
      openedFromList.current = false;
      window.history.back();
      return;
    }
    const url = new URL(window.location.href);
    url.searchParams.delete("request");
    window.history.replaceState(null, "", url);
  }

  function renderRow(campaign: Campaign) {
    const count = counts(offers, campaign.id);
    const consultationUnread = campaign.consultation?.unread || 0;
    const activity = [count.applied ? `지원 ${count.applied}` : "", count.proposed ? `제안 ${count.proposed}` : "", count.talking ? `협의 ${count.talking}` : ""].filter(Boolean);
    return <button key={campaign.id} type="button" aria-pressed={campaign.id === selected} className={campaign.id === selected ? "market-item selected" : "market-item"} onClick={() => openRequest(campaign.id)}>
      <span className="market-row-main">
        <strong>{campaign.title || campaign.brand || "작성 중인 의뢰"}</strong>
        <small>{campaign.status_label} · {campaign.mode === "DIRECT" ? "직접 거래" : "포투런 상담"}{campaign.origin === "PITCH" ? " · 역제안" : ""}</small>
      </span>
      <span className="market-row-meta">
        <span>{activity.length ? activity.join(" · ") : "지원·제안 없음"}</span>
        {consultationUnread > 0 ? <em>새 상담 {consultationUnread}</em> : null}
      </span>
    </button>;
  }

  return <section ref={sectionRef} className={`creator-market business-requests${mobileDetail ? " market-detail-open" : ""}`} aria-label="내 의뢰">
    <SectionHeader title="내 의뢰" actions={<button className="button primary" onClick={onNew}>+ 새 의뢰</button>} />
    {error ? <div role="alert" className="notice">{error}</div> : null}
    {!campaigns.length ? <EmptyState title="아직 작성한 의뢰가 없습니다" description="의뢰를 접수하면 인플루언서에게 공개되거나 포투런 상담이 시작됩니다." actions={<button className="button primary" onClick={onNew}>새 의뢰 작성</button>} /> : <div className="market-layout">
      <div className="market-list" role="group" aria-label="내 의뢰 목록">
        <p className="small-muted">진행 중 {number(active.length)}건{done.length ? ` · 종료 ${number(done.length)}건` : ""}</p>
        {active.map(renderRow)}
        {done.length ? <details open={doneOpen} onToggle={e => setDoneOpen((e.target as HTMLDetailsElement).open)}><summary className="small-muted">종료된 의뢰 {done.length}건</summary>{done.map(renderRow)}</details> : null}
      </div>
      {current ? <article className="matching-card market-detail ph-no-capture">
        <button type="button" className="button quiet market-back" onClick={showList}>← 의뢰 목록</button>
        <div className="card-heading"><div><p className="eyebrow">{current.origin === "PITCH" ? "역제안 접수" : current.mode === "DIRECT" ? "직접 거래" : "포투런 상담"}</p><h3>{current.title || current.brand || "작성 중인 의뢰"}</h3></div><Badge tone={CAMPAIGN_TONES[current.status] || "neutral"}>{current.status_label}</Badge></div>
        <dl className="detail-list">{[["브랜드", current.brand], ["희망 PPL 유형", current.desired_ppl_type_label || "미정"], ["희망 일정", current.schedule || "협의 중"], ["공개 상태", current.origin === "PITCH" ? "역제안 전용(비공개)" : current.mode === "DIRECT" ? (current.published_at ? "인플루언서 공개 중" : "비공개") : "운영 중재"]].map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
        {current.public_note ? <p>{current.public_note}</p> : null}
        <div className="form-actions">
          {current.status === "DRAFT" ? <button className="button primary" onClick={() => onEdit(current)}>의뢰서 이어쓰기</button> : null}
          {current.origin === "PITCH" && !CLOSE_HIDDEN.includes(current.status) ? <button className="button primary" onClick={() => onEdit(current)}>조건 보완하기</button> : null}
          {current.origin !== "PITCH" && current.mode === "DIRECT" && !PUBLISH_HIDDEN.includes(current.status) ? <button className="button quiet" onClick={() => onPublish(current, !current.published_at)}>{current.published_at ? "비공개로 전환" : "캠페인 공개"}</button> : null}
          {!CLOSE_HIDDEN.includes(current.status) ? <button className="button danger" onClick={() => onClose(current)}>의뢰 종료</button> : null}
        </div>
        <ApplicantList campaignId={current.id} offers={offers} onOpenThread={onOpenThread} />
        {current.status !== "DRAFT" && current.mode !== "DIRECT" ? <ConsultationRoom key={current.id} campaign={current} csrf={csrf} onChanged={onChanged} onError={setError} /> : null}
      </article> : null}
    </div>}
  </section>;
}
