import { useTranslation } from "react-i18next";
import { cn } from "@/lib/utils";

const STEPS = ["account", "code", "emergency"] as const;

/** Where the person is in the three steps of the first setup. The bars turn around with the page. */
export function SetupSteps({ current }: { current: (typeof STEPS)[number] }) {
  const { t } = useTranslation();
  const at = STEPS.indexOf(current);
  return (
    <nav aria-label={t("setup.steps.label", { current: at + 1, total: STEPS.length })}>
      <ol className="grid grid-cols-3 gap-2">
        {STEPS.map((s, i) => (
          <li key={s} className="grid gap-1.5" aria-current={i === at ? "step" : undefined}>
            <span className={cn("h-1 rounded-full", i <= at ? "bg-foreground" : "bg-border")} aria-hidden />
            <span className={cn("text-xs", i === at ? "font-medium" : "text-muted-foreground")}>
              {t(`setup.steps.${s}`)}
            </span>
          </li>
        ))}
      </ol>
    </nav>
  );
}
