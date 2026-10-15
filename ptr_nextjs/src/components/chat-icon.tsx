import type { ReactNode } from "react";

const paths = {
  attach: (
    <path d="m8 13 6.6-6.6a3 3 0 0 1 4.2 4.2L10 19.4a5 5 0 0 1-7.1-7.1L12 3.2a2 2 0 0 1 2.8 2.8L6 14.8a1 1 0 0 0 1.4 1.4L16 7.6" />
  ),
  send: (
    <>
      <path d="m21 3-7 18-4-7-7-4 18-7Z" />
      <path d="m10 14 5-5" />
    </>
  ),
  trash: <path d="M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7m4-7v7" />,
  restore: <path d="M3 10a9 9 0 1 1 2 9M3 4v6h6M12 7v5l3 2" />,
  close: <path d="m6 6 12 12M6 18 18 6" />,
  back: <path d="m14 5-7 7 7 7M7 12h14" />,
  down: <path d="M12 4v16m-6-6 6 6 6-6" />,
  more: (
    <>
      <circle cx="5" cy="12" r="1" />
      <circle cx="12" cy="12" r="1" />
      <circle cx="19" cy="12" r="1" />
    </>
  ),
  info: (
    <>
      <circle cx="12" cy="12" r="9" />
      <path d="M12 11v6m0-10v.1" />
    </>
  ),
  file: (
    <>
      <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8Z" />
      <path d="M14 2v6h6M8 13h8m-8 4h5" />
    </>
  ),
  search: (
    <>
      <circle cx="10.5" cy="10.5" r="6.5" />
      <path d="m16 16 5 5" />
    </>
  ),
  clock: (
    <>
      <circle cx="12" cy="12" r="9" />
      <path d="M12 7v5l3 2" />
    </>
  ),
  check: <path d="m5 12 4 4L19 6" />,
  menu: <path d="M4 6h16M4 12h16M4 18h16" />,
  spinner: <path d="M21 12a9 9 0 1 1-9-9" />,
} satisfies Record<string, ReactNode>;

export function ChatIcon({ name }: { name: keyof typeof paths }) {
  return (
    <svg
      className={`chat-icon${name === "spinner" ? " chat-icon--spin" : ""}`}
      width="20"
      height="20"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      {paths[name]}
    </svg>
  );
}
