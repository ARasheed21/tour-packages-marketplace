import { type ReactNode, useId } from "react";

import { SECTION_TITLE } from "./titles";

/** One titled part of the home page, as wide as the page's content. */
export function HomeSection({
  id,
  title,
  action,
  children,
}: {
  /** For links that lead here. */
  id?: string;
  title: string;
  action?: ReactNode;
  children: ReactNode;
}) {
  const titleId = useId();
  return (
    <section
      id={id}
      aria-labelledby={titleId}
      className="mx-auto max-w-page px-4 py-11 sm:px-6 md:py-16"
    >
      <div className="mb-5 flex flex-wrap items-center justify-between gap-x-6 gap-y-1 md:mb-7">
        <h2 id={titleId} className={SECTION_TITLE}>
          {title}
        </h2>
        {action}
      </div>
      {children}
    </section>
  );
}
