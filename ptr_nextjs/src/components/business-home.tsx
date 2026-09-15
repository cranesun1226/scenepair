import { number, timestamp } from "@/lib/creator-api";
import type { Campaign, Offer } from "@/lib/matching-api";
import { businessNextAction } from "@/lib/workspace-home";

export function BusinessHome({ campaigns, offers, onOpen, onNew }: { campaigns: Campaign[]; offers: Offer[]; onOpen: (campaign: Campaign, tab: string) => void; onNew: () => void }) {
  const active = campaigns.filter(c => !["CLOSED", "COMPLETED"].includes(c.status));
  const now = Date.now();
  return <section className="workspace-home">
    {!active.length ? <div className="workspace-start"><h2>어떤 인플루언서를 찾으세요?</h2><p>제품과 예산, 타겟을 알려주시면 포투런이 섭외합니다.</p><button className="button primary" onClick={onNew}>인플루언서 찾기</button><p className="small-muted">파일럿 플랫폼 이용료 무료 · 인플루언서 광고 보수 별도</p></div> : <>
      <div className="card-heading"><h2>진행 중인 광고 협업</h2><button className="button quiet" onClick={onNew}>새 요청</button></div>
      <div className="card-list">{active.map(campaign => { const action = businessNextAction(campaign, offers, now); return <article className="matching-card" key={campaign.id}>
        <div className="card-heading"><h3>{campaign.brand || campaign.title}</h3><span className="status-badge">{campaign.status_label}</span></div>
        <p>{number(campaign.budget_min)}~{number(campaign.budget_max)}원 · {campaign.schedule}</p>
        <p className="preserve-text">{campaign.public_note || (campaign.status === "DRAFT" ? "작성한 요청을 이어서 완성해 주세요." : "포투런이 조건을 확인하고 진행 상황을 안내합니다.")}</p>
        {campaign.next_update_at ? <p className="small-muted">다음 안내 {timestamp(campaign.next_update_at)}</p> : null}
        <button className="button primary" onClick={() => onOpen(campaign, action.tab)}>{action.label}</button>
      </article>; })}</div>
    </>}
    {campaigns.some(c => ["CLOSED", "COMPLETED"].includes(c.status)) ? <details className="workspace-history"><summary>지난 협업</summary><div className="card-list">{campaigns.filter(c => ["CLOSED", "COMPLETED"].includes(c.status)).map(c => <article className="matching-card" key={c.id}><div className="card-heading"><h3>{c.title}</h3><span className="status-badge">{c.status_label}</span></div><button className="button quiet" onClick={() => onOpen(c, "requests")}>진행 기록 보기</button></article>)}</div></details> : null}
  </section>;
}
