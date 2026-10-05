import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { createResizeObserver } from "./resize-observer";
import { dateLabel, message, number, type Report, type Row } from "@/lib/creator-api";
import { ageGroupLabel, countryLabel, deviceLabel, genderLabel } from "@/lib/creator-labels";
import { ReportDisclosure } from "./report-disclosure";
import { SectionHeader, Segmented } from "./ui";

export function ReportNote({ report }: { report?: Report }) {
  if (!report) return <p className="report-note">첫 동기화를 기다리고 있습니다.</p>;
  if (report.status === "EMPTY_OR_LIMITED")
    return (
      <p className="report-note">
        <strong>해당 기간의 데이터가 없거나 개인정보 보호로 제공이 제한될 수 있습니다.</strong>
      </p>
    );
  if (report.status !== "AVAILABLE")
    return (
      <p className="report-note">
        <strong>
          {message(report.status)}
          {report.rows.length ? " 아래 값은 이전 수집 데이터입니다." : ""}
        </strong>
      </p>
    );
  return null;
}

export function ReportTable({
  title,
  note,
  report,
  columns,
}: {
  title: string;
  note?: string;
  report?: Report;
  columns: {
    key: string;
    title: string;
    format?: (value: string | number, row: Row) => ReactNode;
  }[];
}) {
  return (
    <section className="report-section">
      <SectionHeader title={title} description={note} />
      {report?.status !== "EMPTY_OR_LIMITED" ? <ReportNote report={report} /> : null}
      {report?.rows.length ? (
        <div className="table-scroll" tabIndex={0} aria-label={`${title} 표`}>
          <table>
            <thead>
              <tr>
                {columns.map((c) => (
                  <th key={c.key} scope="col">
                    {c.title}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {report.rows.map((row, index) => (
                <tr key={index}>
                  {columns.map((c) => {
                    const value = row[c.key];
                    return (
                      <td key={c.key}>
                        {value == null ? "—" : c.format ? c.format(value, row) : String(value)}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : report?.status === "EMPTY_OR_LIMITED" || report?.status === "AVAILABLE" ? (
        <p className="report-note">
          선택 기간에 제공된 {title} 데이터가 없습니다. 데이터 부족 또는 YouTube 제공 제한일 수
          있습니다.
        </p>
      ) : null}
    </section>
  );
}

const chartMetrics = [
  { value: "views", label: "조회수", unit: "회" },
  { value: "estimatedMinutesWatched", label: "시청시간", unit: "분" },
  { value: "engagedViews", label: "유효 조회수", unit: "회" },
  { value: "subscribersNet", label: "순증 구독자", unit: "명" },
];

function dailyValue(row: Row, key: string): number | null {
  if (key === "subscribersNet")
    return row.subscribersGained == null || row.subscribersLost == null
      ? null
      : Number(row.subscribersGained) - Number(row.subscribersLost);
  return row[key] == null ? null : Number(row[key]);
}

export function DailyChart({ report }: { report?: Report }) {
  const instructionsId = useId();
  const chart = useRef<HTMLElement>(null);
  const [width, setWidth] = useState(360);
  useEffect(() => {
    const node = chart.current;
    if (!node) return;
    const measure = () => setWidth(Math.max(240, node.clientWidth));
    const observer = createResizeObserver(measure);
    observer.observe(node);
    measure();
    return () => observer.disconnect();
  }, []);
  const [metric, setMetric] = useState("views");
  const [activeDay, setActiveDay] = useState<string | null>(null);
  const selected = chartMetrics.find((item) => item.value === metric) || chartMetrics[0];
  const rows = report?.rows.filter((row) => typeof row.day === "string") || [];
  const values = rows
    .map((row) => ({ day: String(row.day), value: dailyValue(row, metric) }))
    .filter(
      (row): row is { day: string; value: number } =>
        row.value !== null && Number.isFinite(row.value),
    );
  const max = Math.max(0, ...values.map((row) => row.value));
  const min = Math.min(0, ...values.map((row) => row.value));
  const first = values.length ? Date.parse(`${values[0].day}T00:00:00Z`) : 0;
  const last = values.length ? Date.parse(`${values.at(-1)?.day}T00:00:00Z`) : 0;
  const x = (day: string) =>
    18 +
    ((Date.parse(`${day}T00:00:00Z`) - first) / Math.max(86400000, last - first)) * (width - 36);
  const y = (value: number) => 170 - ((value - min) / Math.max(1, max - min)) * 145;
  const segments: (typeof values)[] = [];
  for (const row of values) {
    const current = segments.at(-1);
    if (
      !current?.length ||
      Date.parse(`${row.day}T00:00:00Z`) - Date.parse(`${current.at(-1)?.day}T00:00:00Z`) > 86400000
    )
      segments.push([row]);
    else current.push(row);
  }
  const tickDays = values.filter(
    (row, index) =>
      index === 0 ||
      index === values.length - 1 ||
      (row.day.endsWith("-01") &&
        x(row.day) - x(values[0].day) > 55 &&
        x(values.at(-1)!.day) - x(row.day) > 55),
  );
  const activeIndex = Math.max(
    0,
    values.findIndex((row) => row.day === activeDay),
  );
  const selectedIndex =
    activeDay && values[activeIndex]?.day === activeDay
      ? activeIndex
      : Math.max(0, values.length - 1);
  const active = values[selectedIndex];
  function selectPointerDay(event: React.PointerEvent<SVGSVGElement>) {
    const point = event.currentTarget.createSVGPoint();
    point.x = event.clientX;
    point.y = event.clientY;
    const matrix = event.currentTarget.getScreenCTM();
    if (!matrix) return;
    const chartX = point.matrixTransform(matrix.inverse()).x;
    const nearest = values.reduce(
      (best, row, index) =>
        Math.abs(x(row.day) - chartX) < Math.abs(x(values[best].day) - chartX) ? index : best,
      0,
    );
    setActiveDay(values[nearest].day);
  }
  return (
    <section ref={chart} className="report-section daily-chart-section">
      <SectionHeader title="일별 추이" description="차트에서 날짜별 수치를 확인하세요." />
      <Segmented
        label="추이 지표"
        value={metric}
        onChange={setMetric}
        options={chartMetrics.map((item) => ({ value: item.value, label: item.label }))}
      />
      {report?.status !== "EMPTY_OR_LIMITED" ? <ReportNote report={report} /> : null}
      {values.length ? (
        <>
          <p className="chart-readout">
            <span>{dateLabel(active.day)}</span>
            <strong>
              {selected.label} {number(active.value, 1)}
              {selected.unit}
            </strong>
          </p>
          <p id={instructionsId} className="sr-only">
            마우스나 터치로 날짜를 선택하고, 좌우 방향키로 날짜를 이동합니다.
          </p>
          <svg
            className="trend-chart trend-chart--interactive"
            viewBox={`0 0 ${width} 210`}
            role="slider"
            tabIndex={0}
            aria-label={`일별 ${selected.label} 날짜 선택`}
            aria-describedby={instructionsId}
            aria-valuemin={1}
            aria-valuemax={values.length}
            aria-valuenow={selectedIndex + 1}
            aria-valuetext={`${dateLabel(active.day)} ${number(active.value, 1)}${selected.unit}`}
            onPointerMove={selectPointerDay}
            onPointerDown={selectPointerDay}
            onKeyDown={(event) => {
              if (
                event.key !== "ArrowLeft" &&
                event.key !== "ArrowRight" &&
                event.key !== "Home" &&
                event.key !== "End"
              )
                return;
              event.preventDefault();
              const next =
                event.key === "Home"
                  ? 0
                  : event.key === "End"
                    ? values.length - 1
                    : Math.max(
                        0,
                        Math.min(
                          values.length - 1,
                          selectedIndex + (event.key === "ArrowRight" ? 1 : -1),
                        ),
                      );
              setActiveDay(values[next].day);
            }}
          >
            <line x1="18" y1="170" x2={width - 18} y2="170" stroke="var(--line-strong)" />
            <line x1="18" y1="95" x2={width - 18} y2="95" stroke="var(--line)" />
            {min < 0 ? (
              <line
                x1="18"
                y1={y(0)}
                x2={width - 18}
                y2={y(0)}
                stroke="var(--line-strong)"
                strokeDasharray="4 4"
              />
            ) : null}
            {segments.map((segment, index) =>
              segment.length > 1 ? (
                <polyline
                  key={index}
                  points={segment.map((row) => `${x(row.day)},${y(row.value)}`).join(" ")}
                  fill="none"
                  stroke="var(--ink)"
                  strokeWidth="2"
                  strokeLinejoin="round"
                  strokeLinecap="round"
                />
              ) : null,
            )}
            {values
              .filter((row) => row.value !== 0)
              .map((row) => (
                <circle key={row.day} cx={x(row.day)} cy={y(row.value)} r="4" fill="var(--ink)" />
              ))}
            <line
              x1={x(active.day)}
              y1="25"
              x2={x(active.day)}
              y2="170"
              stroke="var(--line-strong)"
              strokeDasharray="3 4"
            />
            <circle
              cx={x(active.day)}
              cy={y(active.value)}
              r="6"
              fill="var(--ink)"
              stroke="var(--surface)"
              strokeWidth="2"
            />
            <text x="18" y="20">
              최대 {number(max, 1)}
              {selected.unit}
            </text>
            {tickDays.map((row, index) => (
              <g key={row.day}>
                <line
                  x1={x(row.day)}
                  y1="170"
                  x2={x(row.day)}
                  y2="176"
                  stroke="var(--line-strong)"
                />
                <text
                  x={x(row.day)}
                  y="196"
                  textAnchor={
                    index === 0 ? "start" : index === tickDays.length - 1 ? "end" : "middle"
                  }
                >
                  {row.day.slice(5).replace("-", ".")}
                </text>
              </g>
            ))}
          </svg>
        </>
      ) : report?.status === "EMPTY_OR_LIMITED" || report?.status === "AVAILABLE" ? (
        <p className="report-note">선택 기간에 제공된 일별 {selected.label} 데이터가 없습니다.</p>
      ) : null}
    </section>
  );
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

export function AudienceReports({ reports }: { reports: Record<string, Report> }) {
  const demographics = reports.demographics;
  const countries = reports.countries;
  const devices = reports.devices;
  const hasDemographics = !!demographics?.rows.length;
  const hasCountries = !!countries?.rows.length;
  const hasDevices = !!devices?.rows.length;
  const missing = [
    !hasDemographics && ["AVAILABLE", "EMPTY_OR_LIMITED"].includes(demographics?.status || "")
      ? "연령·성별"
      : null,
    !hasCountries && ["AVAILABLE", "EMPTY_OR_LIMITED"].includes(countries?.status || "")
      ? "국가"
      : null,
  ].filter(Boolean);
  const deviceTable = (
    <ReportDisclosure title="기기별 조회수">
      <ReportTable
        title="기기별 조회수"
        report={devices}
        columns={[
          { key: "deviceType", title: "기기", format: deviceLabel },
          { key: "views", title: "조회수", format: count },
        ]}
      />
    </ReportDisclosure>
  );
  const age = demographicTotals(demographics?.rows || [], "ageGroup")[0];
  const gender = demographicTotals(demographics?.rows || [], "gender")[0];
  const country = [...(countries?.rows || [])]
    .filter((row) => row.views != null)
    .sort((a, b) => Number(b.views) - Number(a.views))[0];
  return (
    <>
      {age || gender || country ? (
        <dl className="audience-summary">
          {[
            ["주요 연령", age ? `${ageGroupLabel(age[0])} · ${number(age[1], 1)}%` : "—"],
            ["주요 성별", gender ? `${genderLabel(gender[0])} · ${number(gender[1], 1)}%` : "—"],
            ["주요 국가", country ? countryLabel(String(country.country)) : "—"],
          ].map(([label, value]) => (
            <div key={label}>
              <dt>{label}</dt>
              <dd>{value}</dd>
            </div>
          ))}
        </dl>
      ) : null}
      {demographics ? (
        <p className="small-muted">
          집계 기간 {demographics.requested_start} ~ {demographics.requested_end} · 제공된 집계
          비율이며 일부 항목은 제한될 수 있습니다.
        </p>
      ) : null}
      {missing.length ? (
        <div className="audience-unavailable" role="status">
          <strong>
            {missing.length === 2 ? "연령·성별과 국가" : missing[0]} 데이터가 제공되지 않았습니다.
          </strong>
          <span>선택한 기간의 데이터가 부족하거나 YouTube 제공이 제한될 수 있습니다.</span>
        </div>
      ) : null}
      {!hasDemographics &&
      demographics &&
      !["AVAILABLE", "EMPTY_OR_LIMITED"].includes(demographics.status) ? (
        <ReportNote report={demographics} />
      ) : null}
      {!hasCountries &&
      countries &&
      !["AVAILABLE", "EMPTY_OR_LIMITED"].includes(countries.status) ? (
        <ReportNote report={countries} />
      ) : null}
      {!hasDemographics && !hasCountries && hasDevices ? deviceTable : null}
      {hasDemographics || hasCountries ? (
        <div className="audience-report-grid">
          {hasDemographics ? (
            <section className="report-section">
              <SectionHeader title="시청자 연령·성별" description="YouTube 로그인 시청자 기준" />
              <div className="audience-composition">
                {(
                  [
                    ["연령", demographicTotals(demographics.rows, "ageGroup"), ageGroupLabel],
                    ["성별", demographicTotals(demographics.rows, "gender"), genderLabel],
                  ] as const
                ).map(([heading, totals, label]) => (
                  <div key={heading}>
                    <h3>{heading}</h3>
                    {totals.map(([key, value]) => (
                      <div className="audience-composition-row" key={key}>
                        <span>{label(key)}</span>
                        <div className="audience-composition-track">
                          <span style={{ width: `${Math.max(0, Math.min(100, value))}%` }} />
                        </div>
                        <strong>{number(value, 1)}%</strong>
                      </div>
                    ))}
                  </div>
                ))}
              </div>
            </section>
          ) : null}
          {hasCountries ? (
            <ReportTable
              title="국가별 조회수"
              note="조회 발생 국가 기준"
              report={countries}
              columns={[
                { key: "country", title: "국가", format: countryLabel },
                { key: "views", title: "조회수", format: count },
              ]}
            />
          ) : null}
        </div>
      ) : null}
      {hasDemographics || hasCountries || !hasDevices ? deviceTable : null}
    </>
  );
}
