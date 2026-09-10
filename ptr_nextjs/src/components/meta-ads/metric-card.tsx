import { CircleHelp } from "lucide-react";
import { Metric, reasonLabels } from "@/lib/meta-ads";

type Props = { title: string; metric: Metric | undefined; display: (value: Metric["value"]) => string; secondary?: string; definition: string };

export function MetricCard({ title, metric, display, secondary, definition }: Props) {
  const reason = metric?.reason ? reasonLabels[metric.reason] || metric.reason : "";
  return <article className={`meta-metric ${metric?.availability === "provisional" ? "is-provisional" : ""}`}>
    <details>
      <summary>{title}<CircleHelp aria-hidden="true" /></summary>
      <p>{definition}</p>
    </details>
    <strong>{display(metric?.value ?? null)}</strong>
    <span className="metric-support">{secondary || reason || "선택 기간 기준"}</span>
    {metric?.availability === "provisional" && <span className="metric-state">집계 중</span>}
  </article>;
}
