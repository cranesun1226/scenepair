import { message, number, timestamp, type Report, type Row } from "@/lib/creator-api";

const TYPES: Record<string, string> = { videoondemand: "롱폼 일반 영상", shorts: "Shorts", livestream: "라이브", story: "스토리", unspecified: "유형 미확인" };
export function contentTypeLabel(value: string | number) { return TYPES[String(value).replace(/_/g, "").toLowerCase()] || String(value); }
const GENDERS: Record<string, string> = { female: "여성", male: "남성", user_specified: "사용자 지정" };

export function ReportNote({ report }: { report?: Report }) {
  if (!report) return <p className="report-note">첫 동기화를 기다리고 있습니다.</p>;
  return <div className="report-note">
    <span>YouTube 인증 · 채널 전체 · 태평양 시간 기준</span>
    <span>요청 {report.requested_start} ~ {report.requested_end}</span>
    <span>{report.actual_end ? `확인된 데이터 ${report.actual_start} ~ ${report.actual_end}` : "실제 집계 종료일 확인되지 않음"} · 수집 {timestamp(report.collected_at)} (한국 시간)</span>
    {report.status === "EMPTY_OR_LIMITED" ? <strong>반환된 데이터가 없습니다. 활동이 없거나 개인정보 보호 등으로 제한되었을 수 있습니다.</strong> : null}
    {!["AVAILABLE", "EMPTY_OR_LIMITED"].includes(report.status) ? <strong>{message(report.status)}{report.rows.length ? " 아래 값은 이전 수집 데이터입니다." : ""}</strong> : null}
  </div>;
}

export function ReportTable({ title, report, columns }: { title: string; report?: Report; columns: { key: string; title: string; format?: (value: string | number, row: Row) => string }[] }) {
  return <section className="report-section"><h2>{title}</h2><ReportNote report={report} />
    {report?.rows.length ? <div className="table-scroll" tabIndex={0} aria-label={`${title} 표`}><table>
      <thead><tr>{columns.map(c => <th key={c.key} scope="col">{c.title}</th>)}</tr></thead>
      <tbody>{report.rows.map((row, index) => <tr key={index}>{columns.map(c => {
        const value = row[c.key];
        return <td key={c.key}>{value == null ? "—" : c.format ? c.format(value, row) : String(value)}</td>;
      })}</tr>)}</tbody>
    </table></div> : <p className="empty-report">표시할 데이터가 없습니다.</p>}
  </section>;
}

export function DailyChart({ report }: { report?: Report }) {
  const rows = report?.rows.filter(r => r.engagedViews != null) || [];
  const max = Math.max(0, ...rows.map(r => Number(r.engagedViews)));
  const points = rows.map((r, i) => `${42 + (i / Math.max(1, rows.length - 1)) * 690},${170 - (Number(r.engagedViews) / Math.max(1, max)) * 145}`).join(" ");
  return <section className="report-section"><h2>일별 유효 조회수</h2><ReportNote report={report} />
    {rows.length ? <>
      <svg className="trend-chart" viewBox="0 0 770 220" role="img" aria-label={`${rows[0].day}부터 ${rows.at(-1)?.day}까지 일별 유효 조회수. 상세 값은 아래 표에서 확인하세요.`}>
        <line x1="42" y1="170" x2="732" y2="170" stroke="#dfe6e1" />
        <line x1="42" y1="95" x2="732" y2="95" stroke="#eef1ef" />
        <polyline points={points} fill="none" stroke="#267344" strokeWidth="3" strokeLinejoin="round" />
        <text x="42" y="16">최대 {number(max)}회</text><text x="42" y="203">{rows[0].day}</text><text x="732" y="203" textAnchor="end">{rows.at(-1)?.day}</text>
      </svg>
      <details className="daily-details"><summary>일별 상세 데이터 보기</summary><div className="table-scroll" tabIndex={0}><table><thead><tr><th>날짜</th><th>유효 조회수</th><th>조회수</th><th>시청시간(분)</th></tr></thead><tbody>{rows.map(r => <tr key={r.day}><td>{r.day}</td><td>{number(r.engagedViews)}</td><td>{number(r.views)}</td><td>{number(r.estimatedMinutesWatched, 1)}</td></tr>)}</tbody></table></div></details>
    </> : <p className="empty-report">수집이 완료되면 일별 추이를 확인할 수 있습니다.</p>}
  </section>;
}

const count = (value: string | number) => number(value);
export function AudienceReports({ reports }: { reports: Record<string, Report> }) {
  return <>
    <ReportTable title="콘텐츠 유형별 성과" report={reports.content} columns={[
      { key: "creatorContentType", title: "콘텐츠", format: contentTypeLabel },
      { key: "engagedViews", title: "유효 조회수", format: count }, { key: "views", title: "조회수", format: count },
      { key: "averageViewDuration", title: "평균 시청(초)", format: v => number(v, 1) },
    ]} />
    <ReportTable title="시청자 연령·성별" report={reports.demographics} columns={[
      { key: "ageGroup", title: "연령", format: v => String(v).replace("age", "").replace("65-", "65+") },
      { key: "gender", title: "성별", format: v => GENDERS[String(v)] || String(v) },
      { key: "viewerPercentage", title: "로그인 시청자 비율", format: v => `${number(v, 1)}%` },
    ]} />
    <p className="audience-disclaimer">연령·성별은 로그인 시청자에 대한 YouTube 통계입니다. 전체 시청자 구성을 보장하지 않으며, 누락된 구간의 비율을 임의로 보정하지 않습니다.</p>
    <div className="report-grid">{([
      ["countries", "국가별 조회", "country", "국가"], ["devices", "기기별 조회", "deviceType", "기기"],
      ["traffic", "유입 경로별 조회", "insightTrafficSourceType", "유입 경로"],
    ] as const).map(([key, title, dimension, label]) => <ReportTable key={key} title={title} report={reports[key]} columns={[
      { key: dimension, title: label }, { key: "engagedViews", title: "유효 조회수", format: count }, { key: "views", title: "조회수", format: count },
    ]} />)}</div>
  </>;
}
