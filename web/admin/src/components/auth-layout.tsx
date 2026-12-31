import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { useRegion } from "@/api/queries";
import { Logo } from "./logo";
import { RegionBadge } from "./region-badge";

/** Grey streams of requests from many places meet in one gate and leave in the colors of their models. */
function GateArt() {
  return (
    <svg
      viewBox="0 0 520 420"
      preserveAspectRatio="xMidYMid slice"
      className="absolute inset-0 size-full rtl:-scale-x-100"
      aria-hidden="true"
      focusable="false"
    >
      <rect width="520" height="420" className="fill-art" />
      {[40, 130, 210, 290].map((y, i) => (
        <path
          key={y}
          d={`M0 ${y}h70c80 0 80 ${190 - y + i * 8} 160 ${190 - y + i * 8}`}
          className="fill-none stroke-art-quiet"
          strokeWidth="56"
        />
      ))}
      <path d="M230 120c80 0 90-70 290-70" className="fill-none stroke-data-blue" strokeWidth="100" />
      <path d="M230 200c90 0 100 20 290 20" className="fill-none stroke-data-teal" strokeWidth="56" />
      <path d="M230 245c90 0 100 30 290 30" className="fill-none stroke-data-gold" strokeWidth="36" />
      <path d="M230 270c90 0 100 50 290 50" className="fill-none stroke-data-coral" strokeWidth="24" />
      <rect x="226" y="60" width="5" height="240" className="fill-white" />
    </svg>
  );
}

/** The frame of sign-in and setup pages: the form, and the region's promise beside it on a computer. */
export function AuthLayout({ children }: { children: ReactNode }) {
  const { t } = useTranslation();
  const region = useRegion();
  return (
    <div className="grid min-h-dvh lg:grid-cols-2">
      <main id="content" className="flex items-center justify-center px-6 py-12">
        <div className="grid w-full max-w-sm gap-6">
          <div className="flex items-center gap-3">
            <Logo />
            <span className="font-semibold">{t("product")}</span>
            {region && <RegionBadge region={region} className="ms-auto" />}
          </div>
          {children}
        </div>
      </main>
      <aside className="relative hidden overflow-hidden text-white lg:block">
        <GateArt />
        <div className="absolute inset-x-12 bottom-12 grid gap-2">
          <p className="text-xl font-medium">{t("art.title")}</p>
          {region && (
            <p className="text-sm text-white/75">{t(`regionPromise.${region}` as "regionPromise.uae")}</p>
          )}
        </div>
      </aside>
    </div>
  );
}

/** The heading and short text at the top of a sign-in or setup page. */
export function AuthHeading({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="grid gap-2">
      <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
      {children && <p className="text-muted-foreground">{children}</p>}
    </div>
  );
}
