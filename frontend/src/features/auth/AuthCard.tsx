import type { ReactNode } from "react";

/**
 * The frame shared by the account pages, modelled on the reference site's sign-in dialog:
 * a wide-rounded white panel with a centred title, on the soft page background.
 */
export function AuthCard({
  title,
  description,
  children,
  footer,
}: {
  title: string;
  description?: ReactNode;
  children: ReactNode;
  footer?: ReactNode;
}) {
  return (
    <div className="flex justify-center px-4 py-10 sm:py-16">
      <section
        aria-labelledby="auth-title"
        className="w-full max-w-[450px] rounded-panel bg-surface p-6 shadow-panel sm:p-8"
      >
        <h1 id="auth-title" className="text-center text-2xl font-bold text-foreground">
          {title}
        </h1>
        {description ? (
          <p className="mt-2 text-center text-sm text-muted-foreground">{description}</p>
        ) : null}
        <div className="mt-6">{children}</div>
        {footer ? (
          <div className="mt-6 text-center text-sm text-muted-foreground">{footer}</div>
        ) : null}
      </section>
    </div>
  );
}
