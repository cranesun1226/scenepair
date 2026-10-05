import type { ReactNode } from "react";

/** Static placeholders retain the final layout; one live status describes the work. */
export function LoadingState({
  label,
  children,
  className = "",
}: {
  label: string;
  children: ReactNode;
  className?: string;
}) {
  return (
    <>
      <span className="sr-only" role="status">
        {label}
      </span>
      <div className={`loading-state ${className}`.trim()} aria-busy="true">
        <div className="console-skeleton" aria-hidden="true" inert>
          {children}
        </div>
      </div>
    </>
  );
}

export function Placeholder({ className = "" }: { className?: string }) {
  return <span className={`skeleton-block ${className}`.trim()} />;
}

/** Waiting is a quiet shape; zero and unavailable values belong to completed reads. */
export function LoadingCount() {
  return (
    <span className="loading-count" aria-hidden="true">
      <Placeholder />
    </span>
  );
}

export function PlaceholderLines({ count = 3 }: { count?: number }) {
  return (
    <div className="skeleton-lines">
      {Array.from({ length: count }, (_, key) => (
        <Placeholder key={key} />
      ))}
    </div>
  );
}
