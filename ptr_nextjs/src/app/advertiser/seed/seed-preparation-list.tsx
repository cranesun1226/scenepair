"use client";

import Link from "next/link";
import { ArrowRight, Leaf, Plus, RefreshCw } from "lucide-react";
import { Fragment, useCallback, useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { ApiError } from "@/lib/api";
import { PageHeading } from "@/components/page-heading";
import { SeedLifecycleActions } from "./seed-lifecycle-actions";
import { getSeedWorkItems, type SeedList, type SeedListItem, type SeedWorkFilter } from "@/lib/seed";

const filters: Array<[SeedWorkFilter, string]> = [
  ["all", "전체"], ["mine", "내가 할 일"], ["ai", "AI 제작 중"],
  ["review", "검토 중"], ["prepared", "준비 완료"],
];

const nextLabels: Record<string, string> = {
  draft: "이어서 입력하기", analyzing: "AI 제작 진행 보기", input_required: "정보 보완하기",
  product_review_pending: "검토 현황 보기", product_changes_requested: "수정 요청 확인",
  rejected: "접수 결과 보기", creative_editing: "소재 확인하기", generating: "AI 제작 진행 보기",
  creative_review_pending: "예외 검토 보기", prepared: "준비된 광고 보기", archived: "보관 내용 보기",
  migration_pending: "이전 기록 보기", trashed: "삭제 예정 내용 보기",
};

function itemHref(item: SeedListItem) {
  if (item.kind === "preparation") return `/advertiser/seed/${item.id}`;
  if (item.kind === "legacy_product") return `/advertiser/products/${item.id}`;
  return `/advertiser/creatives/${item.id}`;
}

function itemStatusLabel(item: SeedListItem) {
  if (item.active_order) return item.active_order.status_label;
  return item.status === "prepared" ? "광고 준비 완료" : item.status_label;
}

function BreakableDomain({ value }: { value: string }) {
  const parts = value.split(".");
  return <>{parts.map((part, index) => <Fragment key={`${part}-${index}`}>{part}{index < parts.length - 1 ? <>.<wbr /></> : null}</Fragment>)}</>;
}

export function SeedPreparationList({ billingEnabled }: { billingEnabled: boolean }) {
  const router = useRouter();
  const heading = useRef<HTMLHeadingElement>(null);
  const [filter, setFilter] = useState<SeedWorkFilter>("all");
  const [data, setData] = useState<SeedList | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const load = useCallback(async () => {
    setLoading(true); setError("");
    try { setData(await getSeedWorkItems(filter)); }
    catch (caught) {
      if (caught instanceof ApiError && [401, 403].includes(caught.status)) {
        router.replace(caught.code === "CONSENT_REQUIRED" ? "/consents" : "/login?return_to=/advertiser");
      } else setError(caught instanceof Error ? caught.message : "내 광고를 불러오지 못했어요.");
    } finally { setLoading(false); }
  }, [filter, router]);
  useEffect(() => { void load(); }, [load]);

  async function loadMore() {
    if (!data?.next_cursor || loadingMore) return;
    setLoadingMore(true); setError("");
    try {
      const page = await getSeedWorkItems(filter, data.next_cursor);
      setData(current => current ? { ...page, items: [...current.items, ...page.items] } : page);
    } catch (caught) { setError(caught instanceof Error ? caught.message : "다음 광고를 불러오지 못했어요."); }
    finally { setLoadingMore(false); }
  }

  const atLimit = Boolean(data && data.active_count >= data.creation_limit);
  return <>
    <PageHeading title="내 광고" description="진행 상태를 확인하고 다음 작업을 이어가세요." eyebrow={<><Leaf aria-hidden="true" /> 광고 준비</>} headingRef={heading} actions={
      !atLimit ? <Link className="button" href="/advertiser/seed/new"><Plus aria-hidden="true" /> 광고 만들기</Link> : <button className="button" disabled aria-describedby="seed-limit"><Plus aria-hidden="true" /> 광고 만들기</button>
    } />
    {atLimit && <p id="seed-limit" className="seed-limit" role="status">준비 가능한 {data?.creation_limit ?? 0}개를 모두 사용 중이에요. 완료한 광고를 광고 관리 메뉴에서 보관하면 새로 만들 수 있어요.</p>}
    <div className="seed-list-toolbar">
      <nav className="seed-work-filters" aria-label="내 광고 필터">
        {filters.map(([value, label]) => <button key={value} type="button" aria-current={filter === value ? "page" : undefined} onClick={() => setFilter(value)}>{label}<span>{data?.counts[value] ?? 0}</span></button>)}
      </nav>
      <label className="seed-storage-filter"><span className="sr-only">광고 보관함</span><select value={filter === "archived" || filter === "trashed" ? filter : "active"} onChange={event => setFilter(event.target.value === "active" ? "all" : event.target.value as SeedWorkFilter)}><option value="active">진행 중인 광고</option><option value="archived">보관 ({data?.counts.archived ?? 0})</option><option value="trashed">휴지통 ({data?.counts.trashed ?? 0})</option></select></label>
    </div>
    {message && <p role="status" className="seed-stage-notice">{message}</p>}
    {filter === "archived" && <p className="small-text">보관한 광고는 자동 삭제되지 않아요. 다시 작업하거나 휴지통으로 이동할 수 있어요.</p>}
    {filter === "trashed" && <p className="small-text">휴지통으로 이동한 지 30일이 지나면 광고 입력과 소재가 영구 삭제돼요. 그 전에는 복원할 수 있어요. 참가·결제 기록은 유지됩니다.</p>}
    {error && <div className="seed-load-error" role="alert"><p>{error}</p><button className="button small secondary" type="button" onClick={() => void load()}><RefreshCw aria-hidden="true" /> 다시 시도</button></div>}
    {loading && <div className="seed-list" role="status" aria-label="내 광고 목록 불러오는 중">{[1, 2, 3].map(item => <div className="seed-card seed-skeleton" key={item}><span /><span /><span /></div>)}</div>}
    {!loading && data?.items.length === 0 && !error && <section className="account-empty seed-empty"><Leaf aria-hidden="true" /><h2>{filter === "all" ? "첫 광고를 만들어보세요" : "선택한 조건에 맞는 광고가 없어요"}</h2><p>{filter === "all" ? "제품 주소와 제공자를 입력하면 AI가 광고 초안 제작까지 이어갑니다." : "다른 필터에서 광고 준비 상태를 확인해보세요."}</p>{filter === "all" ? !atLimit && <Link className="button" href="/advertiser/seed/new">광고 만들기</Link> : <button className="button secondary" onClick={() => setFilter("all")}>전체 보기</button>}</section>}
    {!loading && data && data.items.length > 0 && <div className="seed-list">{data.items.map(item => {
      const href = itemHref(item);
      const legacy = item.kind !== "preparation";
      const domainOnly = !item.product_name && Boolean(item.domain);
      return <article className={`seed-card ${legacy ? "seed-card-legacy" : ""}`} key={`${item.kind}-${item.id}`}>
        <div className="seed-card-main">{item.thumbnail_url && <img className="seed-card-thumbnail" src={item.thumbnail_url} alt="" />}<div className="seed-card-title"><span className={`seed-status seed-status-${item.status}`}>{itemStatusLabel(item)}</span><h2 className={domainOnly ? "seed-domain-title" : undefined} title={domainOnly ? item.domain : undefined}><Link href={href}>{domainOnly ? <BreakableDomain value={item.domain} /> : item.product_name || "이름 없는 제품"}</Link></h2>{!domainOnly && <p title={item.domain}>{item.domain}</p>}</div><Link className="seed-card-link" href={href}>{nextLabels[item.status] ?? "내용 보기"}<ArrowRight aria-hidden="true" /></Link></div>
        {legacy ? <p className="seed-migration-note">이전 제품과 제작 이력은 그대로 보존됩니다. 연결이 끝나면 같은 광고 작업 공간에서 이어갈 수 있어요.</p> : <dl><div><dt>경쟁군</dt><dd>{item.cohort_name || "AI 확인 후 안내"}</dd></div><div><dt>준비된 소재</dt><dd>{item.ready_count ?? 0}개</dd></div><div><dt>선택한 소재</dt><dd>{item.selected_count ?? 0}개</dd></div><div><dt>최근 변경</dt><dd><time dateTime={item.updated_at}>{new Intl.DateTimeFormat("ko-KR", { dateStyle: "medium", timeStyle: "short" }).format(new Date(item.updated_at))}</time></dd></div></dl>}
        {!legacy && <div className="seed-card-actions">
          {item.allowed_actions?.includes("edit_draft") && <Link className="button small secondary" href={`${href}?edit=creative`}>소재 수정</Link>}
          {item.allowed_actions?.includes("edit_product") && <Link className="button small secondary" href={`${href}?edit=product`}>제품 정보 수정</Link>}
          {item.active_order && <Link className="button small secondary" href={`/advertiser/seed/orders/${item.active_order.id}`}>참가 내역 · 수정·삭제는 참가 취소 후 가능</Link>}
          {item.purge_after && <small>{new Intl.DateTimeFormat("ko-KR", { dateStyle: "medium", timeStyle: "short" }).format(new Date(item.purge_after))} 이후 영구 삭제</small>}
          <SeedLifecycleActions id={item.id} version={item.lock_version ?? 0} name={item.product_name || item.domain} status={item.status} actions={item.allowed_actions ?? []} onUpdated={async (_, notice) => { setMessage(notice); await load(); heading.current?.focus(); }} />
        </div>}
      </article>;
    })}</div>}
    <details className="seed-list-guide"><summary>광고 준비는 어떻게 진행되나요?</summary><p><strong>제품 등록 → AI 제작 → 확인·완료</strong></p><p>{billingEnabled ? "준비 완료 후 테스트 참가를 신청할 수 있어요. 실제 청구와 광고 집행은 없습니다." : "광고 준비가 끝나도 결제하거나 광고를 자동 집행하지 않아요."}</p></details>
    {data?.next_cursor && <button className="button secondary seed-more" type="button" disabled={loadingMore} onClick={() => void loadMore()}>{loadingMore ? "불러오는 중…" : "더 보기"}</button>}
  </>;
}
