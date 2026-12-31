import type { ReactNode } from "react";
import { useEffect, useId, useRef } from "react";
import { cn } from "@/lib/utils";

/** The title of a page, a line about it, and its actions: at most one main action. */
export function PageHeader({
  title,
  text,
  actions,
}: {
  title: string;
  text?: string | undefined;
  actions?: ReactNode;
}) {
  return (
    <div className="flex flex-wrap items-start justify-between gap-4">
      <div className="grid gap-1">
        <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
        {text && <p className="text-muted-foreground">{text}</p>}
      </div>
      {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
    </div>
  );
}

/** A part of a settings page: what it is about on one side, the fields on the other. */
export function Section({ title, text, children }: { title: string; text: string; children: ReactNode }) {
  const id = useId();
  return (
    <section aria-labelledby={id} className="grid gap-4 border-t py-6 md:grid-cols-[16rem_1fr] md:gap-8">
      <div className="grid content-start gap-1">
        <h2 id={id} className="font-semibold">
          {title}
        </h2>
        <p className="text-sm text-muted-foreground">{text}</p>
      </div>
      <div className="grid min-w-0 content-start gap-4">{children}</div>
    </section>
  );
}

export function Row({
  title,
  detail,
  children,
}: {
  title: string;
  detail?: string | undefined;
  children?: ReactNode;
}) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-3 border-b pb-3 last:border-b-0">
      <div className="grid">
        <span className="text-sm font-medium">{title}</span>
        {detail && <span className="text-sm text-muted-foreground">{detail}</span>}
      </div>
      {children}
    </div>
  );
}

/** A state, always said in a word; the dot only repeats it. */
export function Badge({
  tone = "quiet",
  children,
}: {
  tone?: "quiet" | "good" | "stop";
  children: ReactNode;
}) {
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-xs font-medium whitespace-nowrap",
        tone === "stop" && "border-destructive/40 text-destructive",
      )}
    >
      <span
        aria-hidden
        className={cn(
          "size-1.5 rounded-full bg-muted-foreground",
          tone === "good" && "bg-data-teal",
          tone === "stop" && "bg-destructive",
        )}
      />
      {children}
    </span>
  );
}

type SwitchProps = {
  label: string;
  detail?: string;
  checked: boolean;
  disabled?: boolean;
  onChange: (checked: boolean) => void;
};

/** On or off, with its label and a line about it; a real checkbox, so keyboards and screen readers know it. */
export function Switch({ label, detail, checked, disabled, onChange }: SwitchProps) {
  const id = useId();
  return (
    <label htmlFor={id} className="flex cursor-pointer items-center justify-between gap-4">
      <span className="grid">
        <span className="text-sm font-medium">{label}</span>
        {detail && <span className="text-sm text-muted-foreground">{detail}</span>}
      </span>
      <span className="relative inline-flex shrink-0">
        <input
          id={id}
          type="checkbox"
          role="switch"
          aria-checked={checked}
          checked={checked}
          disabled={disabled}
          onChange={(e) => onChange(e.target.checked)}
          className="peer sr-only"
        />
        <span
          aria-hidden
          className="h-6 w-10 rounded-full bg-input transition-colors peer-checked:bg-primary peer-focus-visible:ring-2 peer-focus-visible:ring-ring peer-focus-visible:ring-offset-2 peer-disabled:opacity-50"
        />
        <span
          aria-hidden
          className="absolute start-0.5 top-0.5 size-5 rounded-full bg-background shadow transition-transform peer-checked:translate-x-4 rtl:peer-checked:-translate-x-4"
        />
      </span>
    </label>
  );
}

/** A box beside a list, for the record chosen in it. */
export function SidePanel({ title, children }: { title: string; children: ReactNode }) {
  const id = useId();
  const box = useRef<HTMLElement>(null);
  // On a phone the box sits below the list: bring it into view when something is chosen.
  useEffect(() => {
    if (title) box.current?.scrollIntoView?.({ block: "nearest" });
  }, [title]);
  return (
    <section ref={box} aria-labelledby={id} className="grid content-start gap-4 rounded-lg border p-5">
      <h2 id={id} className="text-lg font-semibold">
        {title}
      </h2>
      {children}
    </section>
  );
}
