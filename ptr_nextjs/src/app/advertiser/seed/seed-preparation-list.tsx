"use client";

import Link from "next/link";
import { ArrowRight, Archive, Leaf, Plus, RefreshCw } from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { api, ApiError } from "@/lib/api";
import { getPublicConfig } from "@/lib/config";
import type { SeedList, SeedListItem, SeedStatus } from "@/lib/seed";

const nextLabels: Partial<Record<SeedStatus, string>> = {
  draft: "제품 정보 이어서 입력", analyzing: "분석 진행 확인", input_required: "정보 보완하기",
  product_review_pending: "제품 검토 현황", product_changes_requested: "요청 내용 보완",
  rejected: "접수 결과 확인", creative_editing: "광고 소재 준비", generating: "생성 진행 확인",
  creative_review_pending: "최종 검토 현황", prepared: "준비 내용 보기", archived: "보관 내용 보기",
};

export function SeedPreparationList() {
  const router = useRouter();
  const [items, setItems] = useState<SeedListItem[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const [status, setStatus] = useState("");
  const [archived, setArchived] = useState(false);
  const [enabled, setEnabled] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const load = useCallback(async (append = false, nextCursor?: string | null) => {
    setLoading(true); setError("");
    const params = new URLSearchParams();
    if (status) params.set("status", status);
    if (archived) params.set("include_archived", "true");
    if (append && nextCursor) params.set("cursor", nextCursor);
    try {
      const data = await api<SeedList>(`advertiser/seed-preparations/?${params}`);
      setItems(current => append ? [...new Map([...current, ...data.items].map(item => [item.id, item])).values()] : data.items);
      setCursor(data.next_cursor);
    } catch (caught) {
      if (caught instanceof ApiError && [401, 403].includes(caught.status)) {
        router.replace(caught.code === "CONSENT_REQUIRED" ? "/consents" : "/login?return_to=/advertiser/seed");
        return;
      }
      setError(caught instanceof Error ? caught.message : "Seed 준비 목록을 불러오지 못했어요.");
    } finally { setLoading(false); }
  }, [archived, router, status]);

  useEffect(() => { void getPublicConfig().then(config => setEnabled(config.seed_preparation_enabled)).catch(() => undefined); }, []);
  useEffect(() => { void load(); }, [load]);

  const activeCount = useMemo(() => items.filter(item => item.status !== "archived").length, [items]);
  const atLimit = activeCount >= 5;

  return <>
    <div className="seed-heading">
      <div><span className="seed-kicker"><Leaf aria-hidden="true" /> SEED PREPARATION</span><h1>내 Seed 광고 준비</h1><p>제품을 검토하고 첫 광고 소재를 준비하세요.</p></div>
      {enabled && !atLimit ? <Link className="button" href="/advertiser/seed/new"><Plus aria-hidden="true" /> 새 제품 준비</Link> : <button className="button" disabled><Plus aria-hidden="true" /> 새 제품 준비</button>}
    </div>
    <div className="seed-stage-notice"><strong>현재는 광고 준비 단계입니다.</strong><span>결제와 집행은 아직 시작되지 않습니다.</span></div>
    {atLimit && <p className="seed-limit" role="status">진행 중인 준비 건을 보관하면 새로 만들 수 있어요.</p>}
    <div className="seed-toolbar">
      <label><span>상태</span><select value={status} onChange={event => setStatus(event.target.value)}><option value="">전체 상태</option><option value="draft">제품 정보</option><option value="product_review_pending">제품 검토 대기</option><option value="creative_editing">소재 준비</option><option value="creative_review_pending">최종 검토 대기</option><option value="prepared">준비 완료</option><option value="rejected">접수 불가</option></select></label>
      <label className="seed-archive-toggle"><input type="checkbox" checked={archived} onChange={event => setArchived(event.target.checked)} /><Archive aria-hidden="true" /> 보관함 보기</label>
    </div>
    {error && <div className="seed-load-error" role="alert"><p>{error}</p><button className="button small secondary" type="button" onClick={() => void load()}><RefreshCw aria-hidden="true" /> 다시 시도</button></div>}
    {loading && items.length === 0 && <div className="seed-list" role="status" aria-label="Seed 준비 목록 불러오는 중">{[1, 2, 3].map(item => <div className="seed-card seed-skeleton" key={item}><span /><span /><span /></div>)}</div>}
    {!loading && !error && items.length === 0 && <section className="account-empty seed-empty"><Leaf aria-hidden="true" /><h2>첫 제품을 준비해보세요.</h2><p>공개 제품 URL을 등록하면 분석과 운영 검토를 거쳐 광고 소재를 준비할 수 있어요.</p>{enabled && <Link className="button" href="/advertiser/seed/new">첫 제품 준비하기</Link>}</section>}
    {items.length > 0 && <div className="seed-list">{items.map(item => <article className="seed-card" key={item.id}>
      <div className="seed-card-main"><div className="seed-card-title"><span className={`seed-status seed-status-${item.status}`}>{item.status_label}</span><h2>{item.product_name || item.domain}</h2><p>{item.domain}</p></div><Link className="seed-card-link" href={`/advertiser/seed/${item.id}`}>{nextLabels[item.status] ?? "상세 보기"}<ArrowRight aria-hidden="true" /></Link></div>
      <dl><div><dt>경쟁군</dt><dd>{item.cohort_name || "검토 후 확정"}</dd></div><div><dt>사용 가능한 초안</dt><dd>{item.ready_count}개</dd></div><div><dt>선택 소재</dt><dd>{item.selected_count}개</dd></div><div><dt>마지막 변경</dt><dd><time dateTime={item.updated_at}>{new Intl.DateTimeFormat("ko-KR", { dateStyle: "medium", timeStyle: "short" }).format(new Date(item.updated_at))}</time></dd></div></dl>
    </article>)}</div>}
    {cursor && <button className="button secondary seed-more" type="button" disabled={loading} onClick={() => void load(true, cursor)}>{loading ? "불러오는 중…" : "20개 더 보기"}</button>}
  </>;
}
