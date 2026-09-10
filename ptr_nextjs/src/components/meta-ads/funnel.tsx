import { ArrowRight, MoreHorizontal } from "lucide-react";
import { ExperimentReport, formatCount, formatPercent } from "@/lib/meta-ads";

function Step({ label, value, rate }: { label: string; value: number | string | null; rate?: string }) {
  return <div className="funnel-step"><span>{label}</span><strong>{formatCount(value)}</strong>{rate && <small>{rate}</small>}</div>;
}

export function Funnel({ report }: { report: ExperimentReport }) {
  const m = report.metrics;
  const partialMeasurement = report.measurement_since && report.period.since < report.measurement_since;
  return <section className="report-section" aria-labelledby="funnel-title"><div className="section-heading"><div><h2 id="funnel-title">전환 흐름</h2><p>Meta와 포투런은 서로 다른 측정 방식으로 집계해요.{partialMeasurement ? ` 포투런 전환은 ${report.measurement_since}부터예요.` : ""}</p></div></div><div className="source-funnel">
    <div className="funnel-group"><h3>Meta</h3><div className="funnel-steps"><Step label="노출" value={m.meta_impressions?.value ?? null}/><ArrowRight aria-hidden="true"/><Step label="링크 클릭" value={m.meta_link_clicks?.value ?? null} rate={`CTR ${formatPercent(m.meta_link_ctr?.value ?? null)}`}/></div></div>
    <div className="measurement-bridge"><MoreHorizontal aria-hidden="true"/><span>측정 방식이 달라<br/>수치가 다를 수 있어요</span></div>
    <div className="funnel-group porturun"><h3>포투런</h3><div className="funnel-steps"><Step label="방문" value={m.tracked_visits?.value ?? null}/><ArrowRight aria-hidden="true"/><Step label="질문" value={m.questionnaire_rate?.numerator ?? null} rate={formatPercent(m.questionnaire_rate?.value ?? null)}/><ArrowRight aria-hidden="true"/><Step label="추천" value={m.match_rate?.numerator ?? null} rate={formatPercent(m.match_rate?.value ?? null)}/><ArrowRight aria-hidden="true"/><Step label="제품 이동" value={m.outbound_visits?.value ?? null} rate={formatPercent(m.outbound_rate?.value ?? null)}/></div></div>
  </div></section>;
}
