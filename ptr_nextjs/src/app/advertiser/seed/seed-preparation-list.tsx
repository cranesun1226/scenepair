"use client";

import Link from "next/link";
import { ArrowRight, Archive, Leaf, Plus, RefreshCw } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { api, ApiError } from "@/lib/api";
import type { SeedList, SeedStatus } from "@/lib/seed";
import { usePagedList } from "@/hooks/use-paged-list";

const states: Array<[SeedStatus, string]> = [
  ["draft", "제품 정보 입력"], ["analyzing", "제품 분석 중"], ["input_required", "정보 보완 필요"],
  ["product_review_pending", "제품 검토 중"], ["product_changes_requested", "수정 요청"],
  ["creative_editing", "소재 선택"], ["generating", "소재 생성 중"],
  ["creative_review_pending", "최종 검토 중"], ["prepared", "준비 완료"], ["rejected", "접수 불가"],
];
const nextLabels: Record<SeedStatus, string> = {
  draft: "이어서 입력하기", analyzing: "분석 진행 보기", input_required: "정보 보완하기",
  product_review_pending: "검토 현황 보기", product_changes_requested: "수정 요청 확인",
  rejected: "접수 결과 보기", creative_editing: "소재 선택하기", generating: "생성 진행 보기",
  creative_review_pending: "최종 검토 보기", prepared: "승인 소재와 다음 단계", archived: "보관 내용 보기",
};

export function SeedPreparationList({ billingEnabled }: { billingEnabled: boolean }) {
  const router = useRouter();
  const [status, setStatus] = useState("");
  const [archived, setArchived] = useState(false);
  const fetchPage = useCallback((cursor?: string) => {
    const params = new URLSearchParams();
    if (status) params.set("status", status);
    if (archived) params.set("include_archived", "true");
    if (cursor) params.set("cursor", cursor);
    return api<SeedList>(`advertiser/seed-preparations/?${params}`);
  }, [archived, status]);
  const { data, loading, loadingMore, error, retry, loadMore } = usePagedList(fetchPage);
  const [activeCount, setActiveCount] = useState<number | null>(null);
  useEffect(() => { if (data) setActiveCount(data.active_count); }, [data]);
  useEffect(() => {
    if (error instanceof ApiError && [401, 403].includes(error.status)) router.replace(error.code === "CONSENT_REQUIRED" ? "/consents" : "/login?return_to=/advertiser");
  }, [error, router]);
  const atLimit = activeCount !== null && activeCount >= 5;
  const filtered = Boolean(status || archived);
  const resetFilters = () => { setStatus(""); setArchived(false); };

  return <>
    <div className="seed-heading">
      <div><span className="seed-kicker"><Leaf aria-hidden="true" /> 첫 광고 준비</span><h1>내 광고</h1><p>제품을 준비하고, 지금 필요한 작업을 이어가세요.</p></div>
      {activeCount !== null && !atLimit ? <Link className="button" href="/advertiser/seed/new"><Plus aria-hidden="true" /> 새 제품 준비</Link> : <button className="button" disabled aria-describedby={atLimit ? "seed-limit" : undefined}><Plus aria-hidden="true" /> 새 제품 준비</button>}
    </div>
    <div className="seed-stage-notice"><strong>제품 등록 → 제품 검토 → 소재 선택 → 준비 완료</strong><span>{billingEnabled ? "준비 완료 후 테스트 참가를 신청할 수 있어요. 실제 청구와 광고 집행은 없습니다." : "준비가 끝나도 자동으로 결제하거나 광고를 시작하지 않아요."}</span></div>
    {atLimit && <p id="seed-limit" className="seed-limit" role="status">최대 5개까지 동시에 준비할 수 있어요. 완료했거나 중단할 제품의 상세 화면에서 보관해주세요.</p>}
    <div className="seed-toolbar">
      <label><span>상태</span><select value={status} onChange={event => setStatus(event.target.value)}><option value="">전체 상태</option>{states.map(([value, label]) => <option value={value} key={value}>{label}</option>)}</select></label>
      <label className="seed-archive-toggle"><input type="checkbox" checked={archived} onChange={event => setArchived(event.target.checked)} /><Archive aria-hidden="true" /> 보관한 제품 포함</label>
      {filtered && <button className="text-link" onClick={resetFilters}>필터 초기화</button>}
    </div>
    {Boolean(error) && <div className="seed-load-error" role="alert"><p>{error instanceof Error ? error.message : "목록을 불러오지 못했어요."}</p><button className="button small secondary" type="button" onClick={() => void retry()}><RefreshCw aria-hidden="true" /> 다시 시도</button></div>}
    {loading && <div className="seed-list" role="status" aria-label="광고 준비 목록 불러오는 중">{[1, 2, 3].map(item => <div className="seed-card seed-skeleton" key={item}><span /><span /><span /></div>)}</div>}
    {data?.items.length === 0 && !error && <section className="account-empty seed-empty"><Leaf aria-hidden="true" /><h2>{filtered ? "선택한 조건에 맞는 제품이 없어요" : "첫 제품의 광고를 준비해보세요"}</h2><p>{filtered ? "다른 상태를 선택하거나 필터를 초기화해보세요." : "공개된 제품 주소로 시작하세요. 분석과 운영팀 검토를 거쳐 광고 소재를 직접 선택할 수 있어요."}</p>{filtered ? <button className="button secondary" onClick={resetFilters}>전체 제품 보기</button> : !atLimit && <Link className="button" href="/advertiser/seed/new">첫 제품 준비하기</Link>}</section>}
    {data && data.items.length > 0 && <div className="seed-list" aria-busy={loadingMore}>{data.items.map(item => <article className="seed-card" key={item.id}>
      <div className="seed-card-main"><div className="seed-card-title"><span className={`seed-status seed-status-${item.status}`}>{item.status_label}</span><h2><Link href={`/advertiser/seed/${item.id}`}>{item.product_name || item.domain}</Link></h2><p>{item.domain}</p></div><Link className="seed-card-link" href={`/advertiser/seed/${item.id}`}>{nextLabels[item.status]}<ArrowRight aria-hidden="true" /></Link></div>
      <dl><div><dt>경쟁군 · 비슷한 고객의 제품</dt><dd>{item.cohort_name || "제품 검토 후 안내"}</dd></div><div><dt>준비된 소재</dt><dd>{item.ready_count}개</dd></div><div><dt>선택한 소재</dt><dd>{item.selected_count}개</dd></div><div><dt>최근 변경</dt><dd><time dateTime={item.updated_at}>{new Intl.DateTimeFormat("ko-KR", { dateStyle: "medium", timeStyle: "short" }).format(new Date(item.updated_at))}</time></dd></div></dl>
    </article>)}</div>}
    {data?.next_cursor && <button className="button secondary seed-more" type="button" disabled={loadingMore} onClick={() => void loadMore()}>{loadingMore ? "불러오는 중…" : "더 보기"}</button>}
  </>;
}
