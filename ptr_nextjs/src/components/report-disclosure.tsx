"use client";
import { DisclosureCaret } from "./ui";
import { useEffect, useId, useState, type ReactNode } from "react";
/** Secondary reports remain expanded on desktop and can be opened independently on mobile. */
export function ReportDisclosure({ title, children }: { title: string; children: ReactNode }) {
  const [wide, setWide] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const id = useId();
  useEffect(() => {
    const query = window.matchMedia("(min-width: 768px)");
    const update = () => setWide(query.matches);
    update();
    query.addEventListener("change", update);
    return () => query.removeEventListener("change", update);
  }, []);
  return (
    <section className="report-disclosure">
      <button
        type="button"
        className="report-disclosure-toggle"
        aria-expanded={wide || expanded}
        aria-controls={id}
        onClick={() => setExpanded((value) => !value)}
      >
        <span className="disclosure-label">{title}</span>
        <DisclosureCaret />
      </button>
      <div id={id} hidden={!wide && !expanded}>
        {children}
      </div>
    </section>
  );
}
