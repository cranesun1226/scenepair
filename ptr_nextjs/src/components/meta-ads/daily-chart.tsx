"use client";

import { useMemo, useState } from "react";
import { Table2 } from "lucide-react";
import { ReportSeries, formatCount, formatMoney, shortDate } from "@/lib/meta-ads";

type Key = "meta_spend" | "meta_link_clicks" | "outbound_visits";
const options: { key: Key; label: string; unit: string }[] = [
  { key: "meta_spend", label: "집행액", unit: "원" },
  { key: "meta_link_clicks", label: "링크 클릭", unit: "회" },
  { key: "outbound_visits", label: "제품 이동", unit: "회" },
];

export function DailyChart({ series }: { series: ReportSeries[] }) {
  const [active, setActive] = useState<Key>("meta_spend");
  const [table, setTable] = useState(false);
  const values = useMemo(() => series.map(row => row[active] === null ? null : Number(row[active])), [series, active]);
  const max = Math.max(...values.filter((value): value is number => value !== null), 1);
  const width = 960, height = 250, left = 52, top = 18, bottom = 42;
  const plotWidth = width - left - 16, plotHeight = height - top - bottom;
  const step = series.length <= 1 ? plotWidth : plotWidth / (series.length - 1);
  const barWidth = Math.min(46, Math.max(10, step * .58));
  const labelEvery = Math.max(1, Math.ceil(series.length / 10));
  const x = (index: number) => left + (series.length === 1 ? plotWidth / 2 : index * plotWidth / (series.length - 1));
  const y = (value: number) => top + plotHeight - value / max * plotHeight;
  const availablePoints = values.map((value, index) => value === null ? null : `${x(index)},${y(value)}`);

  return <section className="report-section chart-section" aria-labelledby="daily-title">
    <div className="section-heading chart-heading"><div><h2 id="daily-title">일별 변화</h2><p>한 번에 하나의 지표와 단위만 비교해요.</p></div><button className="quiet-button" type="button" onClick={() => setTable(value => !value)} aria-expanded={table}><Table2 aria-hidden="true" />{table ? "차트로 보기" : "표로 보기"}</button></div>
    <div className="metric-tabs" role="tablist" aria-label="일별 지표">{options.map(option => <button key={option.key} type="button" role="tab" aria-selected={active === option.key} onClick={() => setActive(option.key)}>{option.label}</button>)}</div>
    {table ? <div className="report-table-wrap"><table><caption>선택 기간 일별 {options.find(option => option.key === active)?.label}</caption><thead><tr><th scope="col">날짜</th><th scope="col">값</th><th scope="col">상태</th></tr></thead><tbody>{series.map((row, index) => <tr key={row.date}><th scope="row">{row.date}</th><td>{active === "meta_spend" ? formatMoney(values[index]) : formatCount(values[index])}</td><td>{row[active] === null ? "누락" : (active === "outbound_visits" ? row.availability_by_source.porturun : row.availability_by_source.meta) === "provisional" ? "집계 중" : "집계됨"}</td></tr>)}</tbody></table></div> : <><div className={`chart-frame ${series.length > 14 ? "is-wide" : ""}`}>
      <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-labelledby="chart-title chart-desc">
        <title id="chart-title">{options.find(option => option.key === active)?.label} 일별 차트</title><desc id="chart-desc">{series.length}일간 값을 0 기준으로 표시합니다. 누락은 빈 구간, 집계 중인 값은 점선으로 표시합니다.</desc>
        {[0, .5, 1].map(tick => <g key={tick}><line x1={left} x2={width - 16} y1={top + plotHeight * (1 - tick)} y2={top + plotHeight * (1 - tick)} className="chart-grid"/><text x={left - 10} y={top + plotHeight * (1 - tick) + 4} textAnchor="end">{Math.round(max * tick).toLocaleString("ko-KR")}</text></g>)}
        {active === "meta_spend" ? values.map((value, index) => value === null ? null : <rect key={series[index].date} x={x(index) - barWidth / 2} y={y(value)} width={barWidth} height={top + plotHeight - y(value)} className={series[index].availability_by_source.meta === "provisional" ? "chart-provisional" : "chart-bar"}/>) : availablePoints.map((point, index) => { if (!point) return null; const next = availablePoints[index + 1]; const state = active === "outbound_visits" ? series[index].availability_by_source.porturun : series[index].availability_by_source.meta; return <g key={series[index].date}>{next && <line x1={x(index)} y1={y(values[index] as number)} x2={x(index + 1)} y2={y(values[index + 1] as number)} className={state === "provisional" ? "chart-line provisional" : "chart-line"}/>}<circle cx={x(index)} cy={y(values[index] as number)} r="5" className={state === "provisional" ? "chart-dot provisional" : "chart-dot"}/></g>; })}
        {series.map((row, index) => (index % labelEvery === 0 || index === series.length - 1) && <text key={row.date} x={x(index)} y={height - 14} textAnchor="middle">{shortDate(row.date)}</text>)}
      </svg>
      <div className="chart-legend"><span className="provisional-key" aria-hidden="true"/> 점선·해칭은 집계 중인 값이에요. 누락 값은 연결하지 않아요.</div>
    </div>{series.length > 14 && <p className="chart-scroll-hint">모바일에서는 차트를 좌우로 움직여 전체 기간을 확인할 수 있어요.</p>}</>}
  </section>;
}
