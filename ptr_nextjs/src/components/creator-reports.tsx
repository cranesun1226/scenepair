import { useState, type ReactNode } from "react";
import { message, number, type Report, type Row } from "@/lib/creator-api";
import { ageGroupLabel, countryLabel, deviceLabel, genderLabel } from "@/lib/creator-labels";
import { InfoTip, SectionHeader, Segmented } from "./ui";

export function ReportNote({ report }: { report?: Report }) {
  if (!report) return <p className="report-note">첫 동기화를 기다리고 있습니다.</p>;
  if (report.status === "EMPTY_OR_LIMITED")
    return <p className="report-note"><strong>해당 기간의 데이터가 없거나 개인정보 보호로 제공이 제한될 수 있습니다.</strong></p>;
  if (report.status !== "AVAILABLE")
    return <p className="report-note"><strong>{message(report.status)}{report.rows.length ? " 아래 값은 이전 수집 데이터입니다." : ""}</strong></p>;
  return null;
}

export function ReportTable({ title, note, report, columns }: { title: string; note?: string; report?: Report; columns: { key: string; title: string; format?: (value: string | number, row: Row) => ReactNode }[] }) {
  return <section className="report-section"><SectionHeader title={title} actions={note ? <InfoTip label={`${title} 안내`}>{note}</InfoTip> : undefined} />{report?.status !== "EMPTY_OR_LIMITED" ? <ReportNote report={report} /> : null}
    {report?.rows.length ? <div className="table-scroll" tabIndex={0} aria-label={`${title} 표`}><table>
      <thead><tr>{columns.map(c => <th key={c.key} scope="col">{c.title}</th>)}</tr></thead>
      <tbody>{report.rows.map((row, index) => <tr key={index}>{columns.map(c => {
        const value = row[c.key];
        return <td key={c.key}>{value == null ? "—" : c.format ? c.format(value, row) : String(value)}</td>;
      })}</tr>)}</tbody>
    </table></div> : report?.status === "EMPTY_OR_LIMITED" || report?.status === "AVAILABLE" ? <p className="report-note">선택 기간에 제공된 {title} 데이터가 없습니다. 데이터 부족 또는 YouTube 제공 제한일 수 있습니다.</p> : null}
  </section>;
}

const chartMetrics = [
  { value: "views", label: "조회수", unit: "회" },
  { value: "estimatedMinutesWatched", label: "시청시간", unit: "분" },
  { value: "engagedViews", label: "유효 조회수", unit: "회" },
  { value: "subscribersNet", label: "순증 구독자", unit: "명" },
];

function dailyValue(row: Row, key: string): number | null {
  if (key === "subscribersNet") return row.subscribersGained == null || row.subscribersLost == null ? null : Number(row.subscribersGained) - Number(row.subscribersLost);
  return row[key] == null ? null : Number(row[key]);
}

export function DailyChart({ report }: { report?: Report }) {
  const [metric, setMetric] = useState("views");
  const selected = chartMetrics.find(item => item.value === metric) || chartMetrics[0];
  const rows = report?.rows.filter(row => typeof row.day === "string") || [];
  const values = rows.map(row => ({ day: String(row.day), value: dailyValue(row, metric) })).filter((row): row is { day: string; value: number } => row.value !== null && Number.isFinite(row.value));
  const max = Math.max(0, ...values.map(row => row.value));
  const min = Math.min(0, ...values.map(row => row.value));
  const first = values.length ? Date.parse(`${values[0].day}T00:00:00Z`) : 0;
  const last = values.length ? Date.parse(`${values.at(-1)?.day}T00:00:00Z`) : 0;
  const x = (day: string) => 42 + ((Date.parse(`${day}T00:00:00Z`) - first) / Math.max(86400000, last - first)) * 690;
  const y = (value: number) => 170 - ((value - min) / Math.max(1, max - min)) * 145;
  const segments: typeof values[] = [];
  for (const row of values) {
    const current = segments.at(-1);
    if (!current?.length || Date.parse(`${row.day}T00:00:00Z`) - Date.parse(`${current.at(-1)?.day}T00:00:00Z`) > 86400000) segments.push([row]);
    else current.push(row);
  }
  return <section className="report-section"><SectionHeader title="일별 추이" actions={<InfoTip label="유효 조회수 안내">유효 조회수는 첫 프레임을 넘어 시청했거나 클릭·탭해 재생된 횟수입니다. 고유 시청자 수와 다릅니다.</InfoTip>} />
    <Segmented label="추이 지표" value={metric} onChange={setMetric} options={chartMetrics.map(item => ({ value: item.value, label: item.label }))} />{report?.status !== "EMPTY_OR_LIMITED" ? <ReportNote report={report} /> : null}
    {values.length ? <>
      <svg className="trend-chart" viewBox="0 0 770 220" role="img" aria-label={`${values[0].day}부터 ${values.at(-1)?.day}까지 일별 ${selected.label}. 상세 값은 아래 표에서 확인하세요.`}>
        <line x1="42" y1="170" x2="732" y2="170" stroke="var(--line-strong)" />
        <line x1="42" y1="95" x2="732" y2="95" stroke="var(--line)" />
        {segments.map((segment, index) => segment.length > 1 ? <polyline key={index} points={segment.map(row => `${x(row.day)},${y(row.value)}`).join(" ")} fill="none" stroke="var(--ink)" strokeWidth="3" strokeLinejoin="round" /> : null)}
        {values.map(row => <circle key={row.day} cx={x(row.day)} cy={y(row.value)} r="4" fill="var(--ink)" tabIndex={0} aria-label={`${row.day} ${selected.label} ${number(row.value, 1)}${selected.unit}`}><title>{row.day} · {number(row.value, 1)}{selected.unit}</title></circle>)}
        <text x="42" y="16">최대 {number(max, 1)}{selected.unit}</text><text x="42" y="203">{values[0].day}</text><text x="732" y="203" textAnchor="end">{values.at(-1)?.day}</text>
      </svg>
      <details className="daily-details"><summary>일별 상세 데이터 보기</summary><div className="table-scroll" tabIndex={0}><table><thead><tr><th>날짜</th><th>{selected.label} ({selected.unit})</th></tr></thead><tbody>{rows.map(row => <tr key={String(row.day)}><td>{row.day}</td><td>{dailyValue(row, metric) == null ? "—" : number(dailyValue(row, metric), 1)}</td></tr>)}</tbody></table></div></details>
    </> : report?.status === "EMPTY_OR_LIMITED" || report?.status === "AVAILABLE" ? <p className="report-note">선택 기간에 제공된 일별 {selected.label} 데이터가 없습니다.</p> : null}
  </section>;
}

const count = (value: string | number) => number(value);
function demographicTotals(rows: Row[], key: "ageGroup" | "gender") {
  const totals = new Map<string, number>();
  for (const row of rows) {
    const label = row[key];
    const percentage = Number(row.viewerPercentage);
    if (label == null || row.viewerPercentage == null || !Number.isFinite(percentage)) continue;
    totals.set(String(label), (totals.get(String(label)) || 0) + percentage);
  }
  return [...totals.entries()].sort((a, b) => b[1] - a[1]);
}

export function AudienceReports({ reports, onShowNinety }: { reports: Record<string, Report>; onShowNinety?: () => void }) {
  const demographics = reports.demographics;
  return <>
    <section className="report-section"><SectionHeader title="시청자 연령·성별" actions={<InfoTip label="시청자 연령·성별 안내">YouTube가 제공한 로그인 시청자 비율입니다. 전체 시청자 구성을 보장하지 않으며 누락 구간을 100%로 보정하지 않습니다.</InfoTip>} />
      {demographics?.rows.length ? <><div className="audience-composition">{([
        ["연령", demographicTotals(demographics.rows, "ageGroup"), ageGroupLabel],
        ["성별", demographicTotals(demographics.rows, "gender"), genderLabel],
      ] as const).map(([heading, totals, label]) => <div key={heading}><h3>{heading}</h3>{totals.map(([key, value]) => <div className="audience-composition-row" key={key}><span>{label(key)}</span><div className="audience-composition-track"><span style={{ width: `${Math.max(0, Math.min(100, value))}%` }} /></div><strong>{number(value, 1)}%</strong></div>)}</div>)}</div><details className="audience-details"><summary>연령·성별 원본 표 보기</summary><div className="table-scroll" tabIndex={0}><table><thead><tr><th>연령</th><th>성별</th><th>로그인 시청자 비율</th></tr></thead><tbody>{demographics.rows.map((row, index) => <tr key={index}><td>{ageGroupLabel(String(row.ageGroup))}</td><td>{genderLabel(String(row.gender))}</td><td>{number(row.viewerPercentage, 1)}%</td></tr>)}</tbody></table></div></details></> : demographics?.status === "EMPTY_OR_LIMITED" || demographics?.status === "AVAILABLE" ? <p className="report-note">선택 기간에 제공된 연령·성별 데이터가 없습니다. 데이터 부족 또는 YouTube 제공 제한일 수 있습니다.</p> : <ReportNote report={demographics} />}
    </section>
    {reports.demographics?.status === "EMPTY_OR_LIMITED" && onShowNinety ? <button type="button" className="button quiet" onClick={onShowNinety}>90일로 보기</button> : null}
    <ReportTable title="국가별 조회수" note="사람 수나 국적이 아닌 국가별 조회 횟수입니다." report={reports.countries} columns={[{ key: "country", title: "국가", format: countryLabel }, { key: "views", title: "조회수", format: count }]} />
    <details className="audience-details"><summary>기기별 조회수 보기</summary><ReportTable title="기기별 조회수" report={reports.devices} columns={[{ key: "deviceType", title: "기기", format: deviceLabel }, { key: "views", title: "조회수", format: count }]} /></details>
  </>;
}
