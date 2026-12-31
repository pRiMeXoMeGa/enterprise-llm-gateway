import { Link } from "@tanstack/react-router";
import { useTranslation } from "react-i18next";
import { type Me, type Organization, useRegion } from "@/api/queries";
import { buttonStyles } from "@/components/ui/button";

function FinishSetup({ me }: { me: NonNullable<Me> }) {
  const { t } = useTranslation();
  if (!me.platform_owner || me.region_setup_finished !== false) return null;
  return (
    <section aria-labelledby="finish-title" className="grid gap-3 rounded-lg border p-4">
      <h2 id="finish-title" className="font-semibold">
        {t("home.finishSetup")}
      </h2>
      <p className="text-sm text-muted-foreground">{t("home.finishSetupText")}</p>
      <div>
        <Link to="/setup/emergency" className={buttonStyles({ variant: "main" })}>
          {t("home.finishSetup")}
        </Link>
      </div>
    </section>
  );
}

/** The start page of an organization. */
export function OrganizationHome({ me, org }: { me: NonNullable<Me>; org: Organization }) {
  const { t } = useTranslation();
  return (
    <div className="grid gap-6">
      <div className="grid gap-2">
        <h1 className="text-2xl font-semibold tracking-tight">
          {t("home.title", { name: me.user.display_name })}
        </h1>
        <p className="text-muted-foreground">{t("home.intro", { organization: org.name })}</p>
      </div>
      <FinishSetup me={me} />
    </div>
  );
}

/** The start page of a platform owner, for the whole region. */
export function RegionHome({ me }: { me: NonNullable<Me> }) {
  const { t } = useTranslation();
  const region = useRegion();
  return (
    <div className="grid gap-6">
      <div className="grid gap-2">
        <h1 className="text-2xl font-semibold tracking-tight">
          {t("home.title", { name: me.user.display_name })}
        </h1>
        {region && (
          <p className="text-muted-foreground">
            {t("home.ownerIntro", { region: t(`regions.${region}` as "regions.uae") })}
          </p>
        )}
      </div>
      <FinishSetup me={me} />
    </div>
  );
}

/** A page the menu offers that a later step builds. */
export function ComingLater({ title }: { title: string }) {
  const { t } = useTranslation();
  return (
    <div className="grid gap-2">
      <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
      <p className="font-medium">{t("states.comingTitle")}</p>
      <p className="text-muted-foreground">{t("states.comingText")}</p>
    </div>
  );
}

export function NotFound() {
  const { t } = useTranslation();
  return (
    <main id="content" className="mx-auto grid max-w-md gap-3 px-6 py-24">
      <h1 className="text-2xl font-semibold tracking-tight">{t("states.notFoundTitle")}</h1>
      <p className="text-muted-foreground">{t("states.notFoundText")}</p>
      <div>
        <Link to="/" className={buttonStyles({ variant: "main" })}>
          {t("states.goHome")}
        </Link>
      </div>
    </main>
  );
}
