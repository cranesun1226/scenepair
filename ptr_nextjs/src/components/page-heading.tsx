import type { ReactNode, Ref } from "react";

/** 사용자 화면의 제목, 설명, 주요 행동을 같은 순서로 배치한다. */
export function PageHeading({ title, description, eyebrow, actions, headingRef }: {
  title: string;
  description?: string;
  eyebrow?: ReactNode;
  actions?: ReactNode;
  headingRef?: Ref<HTMLHeadingElement>;
}) {
  return <header className="page-heading">
    <div>{eyebrow && <span className="page-eyebrow">{eyebrow}</span>}<h1 ref={headingRef} tabIndex={headingRef ? -1 : undefined}>{title}</h1>{description && <p>{description}</p>}</div>
    {actions && <div className="page-heading-actions">{actions}</div>}
  </header>;
}
