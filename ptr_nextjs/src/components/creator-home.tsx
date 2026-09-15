import { number } from "@/lib/creator-api";
import type { MatchingNotification, Offer } from "@/lib/matching-api";
import type { Channel } from "@/lib/creator-api";
import { groupCreatorOffers } from "@/lib/workspace-home";
import { Badge } from "./ui";

function daysLeft(expires: string) {
  const left = Math.ceil((new Date(expires).getTime() - Date.now()) / 86_400_000);
  return left <= 0 ? "오늘 마감" : `D-${left}`;
}

export function CreatorHome({ name, channel, offers, notifications, onGo, onNotify }: { name: string; channel?: Channel; offers: Offer[]; notifications: MatchingNotification[]; onGo: (tab: string, section?: string) => void; onNotify: () => void }) {
  const groups = groupCreatorOffers(offers, Date.now());
  const pending = groups.proposals.filter(offer => ["SENT", "COUNTER"].includes(offer.status));
  const responded = groups.proposals.filter(offer => offer.status === "INTERESTED");
  const approvals = groups.ongoing.filter(offer => offer.terms_version > 0 && offer.creator_approved_version !== offer.terms_version);
  const unread = notifications.filter(item => !item.read_at);
  const empty = !pending.length && !approvals.length && !unread.length;
  return <section className="workspace-home">
    <div className="card-heading"><h2>다음 할 일</h2></div>
    {!channel ? <div className="workspace-start"><h2>광고 제안을 받을 채널을 연결하세요</h2><p>채널 연결 후 협업 조건을 등록하면 포투런이 광고 제안을 연결합니다.</p></div> : null}
    {channel && channel.status !== "CONNECTED" ? <article className="matching-card"><div className="card-heading"><h3>채널 연결 상태를 확인해 주세요</h3><Badge tone="warn">조치 필요</Badge></div><p className="small-muted">{channel.status === "PAUSED" ? "저장된 YouTube 데이터를 삭제하고 수집을 중단한 상태입니다. 다시 분석하려면 채널을 다시 연결해 주세요." : "YouTube 권한을 다시 연결해야 데이터를 수집할 수 있습니다."}</p><button className="button primary" onClick={() => onGo("settings")}>설정에서 다시 연결</button></article> : null}
    {pending.length ? <article className="matching-card"><div className="card-heading"><h3>응답을 기다리는 제안 {pending.length}개</h3><Badge tone="warn">응답 필요</Badge></div>{pending.map(offer => <p key={offer.id} className="home-offer-row"><strong>{offer.campaign.brand || offer.campaign.title}</strong><span>{number(offer.proposed_fee)}원 · 응답 기한 {daysLeft(offer.expires_at)}</span></p>)}<button className="button primary" onClick={() => onGo("collab", "offers")}>제안 확인·응답하기</button></article> : null}
    {approvals.length ? <article className="matching-card"><div className="card-heading"><h3>최종 조건 승인 대기 {approvals.length}건</h3><Badge tone="info">확인 필요</Badge></div><p className="small-muted">포투런이 조율한 최종 거래 조건이 도착했습니다. 내용을 확인하고 승인해 주세요.</p><button className="button primary" onClick={() => onGo("collab", "offers")}>최종 조건 확인</button></article> : null}
    {responded.length ? <article className="matching-card"><div className="card-heading"><h3>응답을 보낸 제안 {responded.length}개</h3><Badge tone="info">확인 중</Badge></div><p className="small-muted">기업과 포투런이 응답을 확인하고 있습니다. 조건 조율이 필요하면 제안에서 수정할 수 있습니다.</p><button className="button quiet" onClick={() => onGo("collab", "offers")}>보낸 응답 보기</button></article> : null}
    {unread.length ? <article className="matching-card"><div className="card-heading"><h3>읽지 않은 알림 {unread.length}개</h3></div><p className="small-muted">{unread[0].text}</p><button className="button quiet" onClick={onNotify}>알림 확인</button></article> : null}
    {channel && empty ? <article className="matching-card"><h3>지금은 조치할 일이 없습니다</h3><p className="small-muted">새 광고 제안이 도착하거나 진행 상황이 바뀌면 이곳과 알림에서 안내합니다.</p><button className="button quiet" onClick={() => onGo("channel")}>채널 성과 보기</button></article> : null}
  </section>;
}
