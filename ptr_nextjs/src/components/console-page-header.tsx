import type { ReactNode } from "react";

/** Shared title and introduction rhythm, based on the creator home. */
export function ConsolePageHeader({
  title,
  description,
  meta,
  actions,
}: {
  title: string;
  description: string;
  meta?: ReactNode;
  actions?: ReactNode;
}) {
  return (
    <header className="console-page-header">
      <div className="console-page-title-row">
        <h2>{title}</h2>
        {meta}
        {actions ? <div className="console-page-actions">{actions}</div> : null}
      </div>
      <p className="console-page-intro">{description}</p>
    </header>
  );
}
