import { Globe } from "lucide-react";
import { useTranslation } from "react-i18next";
import { cn } from "@/lib/utils";

/** The region is always visible, at the top of every page. */
export function RegionBadge({ region, className }: { region: string; className?: string }) {
  const { t } = useTranslation();
  return (
    <span className={cn("inline-flex items-center gap-1.5 text-sm text-muted-foreground", className)}>
      <Globe className="size-4" aria-hidden />
      {t(`regions.${region}` as "regions.uae")}
    </span>
  );
}
