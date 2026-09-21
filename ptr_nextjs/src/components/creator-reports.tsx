import { message, number, type Report, type Row } from "@/lib/creator-api";
import { ageGroupLabel, contentTypeLabel, countryLabel, deviceLabel, genderLabel, trafficSourceLabel } from "@/lib/creator-labels";
import { EmptyState, InfoTip, SectionHeader } from "./ui";

export function ReportNote({ report }: { report?: Report }) {
  if (!report) return <p className="report-note">첫 동기화를 기다리고 있습니다.</p>;
  if (report.status === "EMPTY_OR_LIMITED")
    return <p className="report-note"><strong>해당 기간의 데이터가 없거나 개인정보 보호로 제공이 제한될 수 있습니다.</strong></p>;
  if (report.status !== "AVAILABLE")
    return <p className="report-note"><strong>{message(report.status)}{report.rows.length ? " 아래 값은 이전 수집 데이터입니다." : ""}</strong></p>;
  return null;
}

export function ReportTable({ title, note, report, columns }: { title: string; note?: string; report?: Report; columns: { key: string; title: string; format?: (value: string | number, row: Row) => string }[] }) {
  return <section className="report-section"><SectionHeader title={title} actions={note ? <InfoTip label={`${title} 안내`}>{note}</InfoTip> : undefined} /><ReportNote report={report} />
    {report?.rows.length ? <div className="table-scroll" tabIndex={0} aria-label={`${title} 표`}><table>
      <thead><tr>{columns.map(c => <th key={c.key} scope="col">{c.title}</th>)}</tr></thead>
      <tbody>{report.rows.map((row, index) => <tr key={index}>{columns.map(c => {
        const value = row[c.key];
        return <td key={c.key}>{value == null ? "—" : c.format ? c.format(value, row) : String(value)}</td>;
      })}</tr>)}</tbody>
    </table></div> : <EmptyState title="표시할 데이터가 없습니다" description={`수집이 완료되면 ${title} 데이터를 확인할 수 있습니다.`} />}
  </section>;
}

export function DailyChart({ report }: { report?: Report }) {
  const rows = report?.rows.filter(r => r.engagedViews != null) || [];
  const max = Math.max(0, ...rows.map(r => Number(r.engagedViews)));
  const points = rows.map((r, i) => `${42 + (i / Math.max(1, rows.length - 1)) * 690},${170 - (Number(r.engagedViews) / Math.max(1, max)) * 145}`).join(" ");
  return <section className="report-section"><SectionHeader title="일별 유효 조회수" actions={<InfoTip label="유효 조회수 안내">유효 조회수와 조회수는 YouTube의 집계 기준이 다른 지표입니다.</InfoTip>} /><ReportNote report={report} />
    {rows.length ? <>
      <svg className="trend-chart" viewBox="0 0 770 220" role="img" aria-label={`${rows[0].day}부터 ${rows.at(-1)?.day}까지 일별 유효 조회수. 상세 값은 아래 표에서 확인하세요.`}>
        <line x1="42" y1="170" x2="732" y2="170" stroke="var(--line-strong)" />
        <line x1="42" y1="95" x2="732" y2="95" stroke="var(--line)" />
        <polyline points={points} fill="none" stroke="var(--ink)" strokeWidth="3" strokeLinejoin="round" />
        <text x="42" y="16">최대 {number(max)}회</text><text x="42" y="203">{rows[0].day}</text><text x="732" y="203" textAnchor="end">{rows.at(-1)?.day}</text>
      </svg>
      <details className="daily-details"><summary>일별 상세 데이터 보기</summary><div className="table-scroll" tabIndex={0}><table><thead><tr><th>날짜</th><th>유효 조회수</th><th>조회수</th><th>시청시간(분)</th></tr></thead><tbody>{rows.map(r => <tr key={r.day}><td>{r.day}</td><td>{number(r.engagedViews)}</td><td>{number(r.views)}</td><td>{number(r.estimatedMinutesWatched, 1)}</td></tr>)}</tbody></table></div></details>
    </> : <EmptyState title="아직 일별 추이가 없습니다" description="수집이 완료되면 일별 추이를 확인할 수 있습니다." />}
  </section>;
}

const count = (value: string | number) => number(value);
export function AudienceReports({ reports }: { reports: Record<string, Report> }) {
  return <>
    <ReportTable title="콘텐츠 유형별 성과" report={reports.content} columns={[
      { key: "creatorContentType", title: "콘텐츠", format: contentTypeLabel },
      { key: "engagedViews", title: "유효 조회수", format: count }, { key: "views", title: "조회수", format: count },
      { key: "averageViewDuration", title: "평균 시청 시간(초)", format: v => number(v, 1) },
    ]} />
    <ReportTable title="시청자 연령·성별" note="연령·성별은 로그인 시청자에 대한 YouTube 통계입니다. 전체 시청자 구성을 보장하지 않으며, 누락된 구간의 비율을 임의로 보정하지 않습니다." report={reports.demographics} columns={[
      { key: "ageGroup", title: "연령", format: ageGroupLabel },
      { key: "gender", title: "성별", format: genderLabel },
      { key: "viewerPercentage", title: "로그인 시청자 비율", format: v => `${number(v, 1)}%` },
    ]} />
    <div className="report-grid">{([
      ["countries", "국가별 조회수", "country", "국가", countryLabel], ["devices", "기기별 조회수", "deviceType", "기기", deviceLabel],
      ["traffic", "유입 경로별 조회수", "insightTrafficSourceType", "유입 경로", trafficSourceLabel],
    ] as const).map(([key, title, dimension, label, format]) => <ReportTable key={key} title={title} report={reports[key]} columns={[
      { key: dimension, title: label, format }, { key: "engagedViews", title: "유효 조회수", format: count }, { key: "views", title: "조회수", format: count },
    ]} />)}</div>
  </>;
}
