import { CircleAlert, Inbox } from "lucide-react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { ApiFailure } from "@/api/client";
import { Button } from "@/components/ui/button";

/** The text for an API refusal, from the language file; an unknown code gets a general text, never the server's. */
export function useErrorText(): (error: unknown) => string {
  const { t, i18n } = useTranslation();
  return (error) => {
    const code = error instanceof ApiFailure ? error.code : "unknown";
    const key = `errors.${code}`;
    return i18n.exists(key) ? t(key as "errors.unknown") : t("errors.unknown");
  };
}

/** Nothing to show yet, with what to do next. */
export function Empty({ title, children }: { title?: string; children?: ReactNode }) {
  const { t } = useTranslation();
  return (
    <div className="grid justify-items-center gap-2 rounded-lg border border-dashed p-8 text-center">
      <Inbox className="size-6 text-muted-foreground" aria-hidden />
      <p className="font-medium">{title ?? t("states.emptyTitle")}</p>
      {children && <div className="text-sm text-muted-foreground">{children}</div>}
    </div>
  );
}

/** "No data": for a figure or a field that has no value, so an empty place never looks like zero. */
export function NoData() {
  const { t } = useTranslation();
  return <span className="text-muted-foreground">{t("common.noData")}</span>;
}

const ROWS = ["first", "second", "third", "fourth", "fifth"];

export function Loading({ rows = 3 }: { rows?: number }) {
  const { t } = useTranslation();
  return (
    <div role="status" aria-live="polite" className="grid gap-2">
      <span className="sr-only">{t("common.loading")}</span>
      {ROWS.slice(0, rows).map((row) => (
        <div key={row} className="h-9 rounded-md bg-muted motion-safe:animate-pulse" />
      ))}
    </div>
  );
}

/** A refusal or failure, said in words, with a way to try again. */
export function Failed({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const { t } = useTranslation();
  const text = useErrorText();
  return (
    <div role="alert" className="grid gap-3 rounded-lg border border-destructive/40 p-4">
      <p className="flex items-center gap-2 font-medium">
        <CircleAlert className="size-4 text-destructive" aria-hidden />
        {t("states.errorTitle")}
      </p>
      <p className="text-sm text-muted-foreground">{text(error)}</p>
      {onRetry && (
        <div>
          <Button onClick={onRetry}>{t("common.tryAgain")}</Button>
        </div>
      )}
    </div>
  );
}

/** A short message after a form, said aloud by screen readers. */
export function FormMessage({ error }: { error: unknown }) {
  const text = useErrorText();
  if (!error) return null;
  return (
    <p role="alert" className="rounded-md border border-destructive/40 p-3 text-sm text-destructive">
      {text(error)}
    </p>
  );
}
