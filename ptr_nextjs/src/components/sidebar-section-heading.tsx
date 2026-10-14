import { LoadingCount } from "./loading-state";

export function SidebarSectionHeading({
  title,
  count,
  open,
  loading = false,
  onToggle,
}: {
  title: string;
  count?: number;
  open: boolean;
  loading?: boolean;
  onToggle?: () => void;
}) {
  return (
    <button
      type="button"
      className="workspace-section-title workspace-fold-toggle"
      aria-expanded={open}
      disabled={loading}
      onClick={onToggle}
    >
      {title}
      <span className="workspace-section-count">{loading ? <LoadingCount /> : (count ?? 0)}</span>
      <svg
        className="fold-chevron"
        width="14"
        height="14"
        viewBox="0 0 20 20"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.8"
        aria-hidden="true"
      >
        <path d="m6 8 4 4 4-4" />
      </svg>
    </button>
  );
}
