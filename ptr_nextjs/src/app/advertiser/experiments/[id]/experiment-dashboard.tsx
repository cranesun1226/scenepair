"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";
import { AlertCircle, ArrowRight, CheckCircle2, RefreshCw, Settings2 } from "lucide-react";
import { useRouter } from "next/navigation";
import { api, ApiError } from "@/lib/api";
import { ExperimentReport, formatCount, formatMoney, formatPercent, kstToday, shiftDate, shortDate } from "@/lib/meta-ads";
import { MetricCard } from "@/components/meta-ads/metric-card";
import { DailyChart } from "@/components/meta-ads/daily-chart";
import { Funnel } from "@/components/meta-ads/funnel";

type Preset = "yesterday" | "7d" | "30d" | "custom";

export function ExperimentDashboard({ id }: { id: string }) {
  const router = useRouter();
  const today = useMemo(kstToday, []);
  const initialUntil = shiftDate(today, -1);
  const [preset, setPreset] = useState<Preset>("7d");
  const [since, setSince] = useState(shiftDate(initialUntil, -6));
  const [until, setUntil] = useState(initialUntil);
  const [includeToday, setIncludeToday] = useState(false);
  const [report, setReport] = useState<ExperimentReport | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [syncMessage, setSyncMessage] = useState("");

  const load = useCallback(async () => {
    setError("");
    try { setReport(await api<ExperimentReport>(`advertiser/experiments/${encodeURIComponent(id)}/report/?since=${since}&until=${until}&compare=previous`)); }
    catch (caught) { if (caught instanceof ApiError && [401, 403].includes(caught.status)) router.replace(caught.code === "CONSENT_REQUIRED" ? "/consents" : `/login?return_to=/advertiser/experiments/${id}`); else setError(caught instanceof Error ? caught.message : "성과를 불러오지 못했어요."); }
  }, [id, router, since, until]);

  useEffect(() => { void load(); }, [load]);

  function choosePreset(next: Preset) {
    setPreset(next);
    if (next === "custom") return;
    const end = includeToday ? today : shiftDate(today, -1);
    const days = next === "yesterday" ? 1 : next === "30d" ? 30 : 7;
    setUntil(end); setSince(shiftDate(end, -(days - 1)));
  }

  function toggleToday() {
    const next = !includeToday; setIncludeToday(next);
    const days = preset === "yesterday" ? 1 : preset === "30d" ? 30 : 7;
    const end = next ? today : shiftDate(today, -1);
    setUntil(end); if (preset !== "custom") setSince(shiftDate(end, -(days - 1)));
  }

  async function refresh() {
    setBusy(true); setSyncMessage("");
    try { await api("advertiser/integrations/meta/sync/", { experiment_id: Number(id) }); setSyncMessage("성과를 새로 가져오고 있어요. 기존 수치는 그대로 확인할 수 있어요."); setTimeout(() => void load(), 5000); }
    catch (caught) { setSyncMessage(caught instanceof Error ? caught.message : "새로고침을 요청하지 못했어요."); }
    finally { setBusy(false); }
  }

  if (!report && !error) return <DashboardSkeleton/>;
  if (error) return <div className="notice" role="alert"><p>{error}</p><button className="text-link" type="button" onClick={() => void load()}>다시 시도</button></div>;
  if (!report) return null;
  const m = report.metrics;
  const periodLabel = `${shortDate(report.period.since)}~${shortDate(report.period.until)}`;
  const freshness = report.freshness.last_success_at ? new Intl.DateTimeFormat("ko-KR", { dateStyle: "short", timeStyle: "short", timeZone: "Asia/Seoul" }).format(new Date(report.freshness.last_success_at)) : "아직 반영 전";
  const hasIssue = report.coverage.missing_dates.length > 0 || report.coverage.provisional_dates.length > 0;
  const partialMeasurement = Boolean(report.measurement_since && report.period.since < report.measurement_since);
  const measurementNote = partialMeasurement ? `${shortDate(report.measurement_since as string)}부터 측정` : undefined;

  return <>
    <nav className="breadcrumb" aria-label="현재 위치"><Link href="/advertiser">내 광고</Link><span>›</span><Link href={`/advertiser/products/${report.product_id}`}>{report.product_name || "제품"}</Link><span>›</span><span aria-current="page">{report.experiment_name}</span></nav>
    <header className="report-header"><div><div className="report-title-row"><h1>{report.experiment_name}</h1><span className="plain-status"><CheckCircle2 aria-hidden="true"/>포투런 {statusLabel(report.experiment_status)}</span><span className="plain-status meta"><CheckCircle2 aria-hidden="true"/>Meta {report.meta_status || "상태 확인"}</span></div></div><Link className="button small" href={`/advertiser/integrations/meta?experiment_id=${report.experiment_id}`}><Settings2 aria-hidden="true"/>Meta 연결 설정</Link></header>
    <section className="report-toolbar" aria-label="조회 기간"><div className="period-controls"><label><span>기간</span><select value={preset} onChange={event => choosePreset(event.target.value as Preset)}><option value="yesterday">어제</option><option value="7d">최근 7일</option><option value="30d">최근 30일</option><option value="custom">직접 선택</option></select></label>{preset === "custom" && <><label><span>시작일</span><input type="date" value={since} max={until} onChange={event => setSince(event.target.value)}/></label><label><span>종료일</span><input type="date" value={until} min={since} max={today} onChange={event => setUntil(event.target.value)}/></label></>}<button type="button" className={`today-toggle ${includeToday ? "selected" : ""}`} aria-pressed={includeToday} onClick={toggleToday}><span aria-hidden="true"/>{includeToday ? "오늘 포함됨" : "오늘 포함"}</button></div><div className="report-meta"><span>{periodLabel} · KST · KRW</span><span className={hasIssue ? "data-note" : ""}>{hasIssue ? <AlertCircle aria-hidden="true"/> : <CheckCircle2 aria-hidden="true"/>}마지막 반영 {freshness}{report.coverage.provisional_dates.length ? " · 일부 날짜 집계 중" : ""}</span><button className="quiet-button" type="button" disabled={busy} onClick={() => void refresh()}><RefreshCw className={busy ? "spin" : ""} aria-hidden="true"/>{busy ? "요청 중" : "새로고침"}</button></div></section>
    {syncMessage && <p className="sync-message" role="status">{syncMessage}</p>}
    <section className="metric-grid" aria-label="핵심 성과"><MetricCard title="Meta 집행액" metric={m.meta_spend} display={formatMoney} definition="Meta Insights의 선택 캠페인 spend 합계예요. 청구서·세금·포투런 수수료를 포함한 총결제액은 아니에요."/><MetricCard title="광고 링크 클릭" metric={m.meta_link_clicks} display={formatCount} secondary={m.meta_link_ctr?.value !== null ? `CTR ${formatPercent(m.meta_link_ctr.value)} · 클릭당 ${formatMoney(m.meta_link_cpc?.value ?? null)}` : undefined} definition="Meta inline_link_clicks예요. 전체 클릭이나 제품 이동 수와는 달라요."/><MetricCard title="제품 이동" metric={m.outbound_visits} display={formatCount} secondary={measurementNote} definition="같은 방문·실험에서 추천 후 외부 제품으로 처음 이동한 횟수예요."/><MetricCard title="이동당 비용 · 참고" metric={m.cost_per_outbound} display={formatMoney} definition="측정 확인 이후 완전한 날짜의 Meta 집행액을 포투런 제품 이동 수로 나눈 참고값이에요."/></section>
    <section className="report-section insight-section" aria-labelledby="insight-title"><div className="section-heading"><div><h2 id="insight-title">지금 확인할 내용</h2><p>집계 규칙으로 확인한 항목을 최대 2개만 보여드려요.</p></div></div>{report.insights.length ? <ol className="insight-list">{report.insights.map((insight, index) => <li key={insight.rule_id}><span className="insight-index">{index + 1}</span><div><h3>{insight.title}</h3><p>집계가 완료된 {shortDate(insight.evidence.since)}~{shortDate(insight.evidence.until)} 기준 · {insight.rationale}</p></div><Link className="insight-action" href={insight.rule_id === "reconnect_required" ? "/advertiser/integrations/meta" : `/advertiser/products/${report.product_id}`}>{insight.action}<ArrowRight aria-hidden="true"/></Link></li>)}</ol> : <p className="empty-insight">선택한 기간에 우선 확인할 항목이 없어요. 성과 수치와 집계 기준을 함께 살펴보세요.</p>}</section>
    <DailyChart series={report.series}/><Funnel report={report}/>
    <section className="report-bottom"><article><h2>운영팀 공개 요약</h2><p>{report.public_summary || "운영팀 공개 요약을 준비하고 있어요."}</p></article><article><h2>수동 누적 실적 · 별도 기준일</h2><dl><div><dt>집행액</dt><dd>{formatMoney(report.manual_reference.spend)}</dd></div><div><dt>수동 전환</dt><dd>{formatCount(report.manual_reference.reported_conversions)}</dd></div><div><dt>기준일</dt><dd>{report.manual_reference.report_as_of || "—"}</dd></div></dl><p>기간 선택과 무관한 운영자 수동 참고값이며 Meta 집행액에 더하지 않아요.</p></article><article><h2>집계 정의 · 출처 · 측정 범위</h2><dl><div><dt>Meta 출처</dt><dd>캠페인 단위 Insights</dd></div><div><dt>포투런 출처</dt><dd>{partialMeasurement ? `${report.measurement_since}부터` : "전용 실험 링크 방문 코호트"}</dd></div><div><dt>누락 날짜</dt><dd>{missingDateLabel(report.coverage.missing_dates)}</dd></div></dl></article></section>
  </>;
}

function statusLabel(status: string) { return ({ running: "진행 중", paused: "일시 중지", completed: "완료", draft: "준비 중" } as Record<string, string>)[status] || status; }
function missingDateLabel(dates: string[]) { if (!dates.length) return "없음"; if (dates.length === 1) return dates[0]; return `${dates.length}일 · ${shortDate(dates[0])}~${shortDate(dates[dates.length - 1])}`; }
function DashboardSkeleton() { return <div className="dashboard-skeleton" role="status" aria-live="polite"><span className="sr-only">최근 성과부터 가져오고 있어요.</span><div/><div/><section>{[0, 1, 2, 3].map(item => <i key={item}/>)}</section><div/></div>; }
