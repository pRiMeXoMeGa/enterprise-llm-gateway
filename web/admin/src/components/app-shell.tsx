import { Menu } from "@base-ui/react/menu";
import { Popover } from "@base-ui/react/popover";
import { Link, useNavigate } from "@tanstack/react-router";
import type { TFunction } from "i18next";
import { Bell, ChevronsUpDown, Menu as MenuIcon, Search } from "lucide-react";
import { type ReactNode, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { type Me, type Organization, permissionsIn, useRegion, useStandIns } from "@/api/queries";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { cn } from "@/lib/utils";
import { allowedMenu, type MenuItem, REGION_MENU } from "@/menu";
import { keepSignedIn, lastOrganization, signOut } from "@/session";
import { applyTheme, savedTheme, type Theme } from "@/theme";
import { Logo } from "./logo";
import { RegionBadge } from "./region-badge";
import { SearchDialog, type SearchPage } from "./search";

const popup =
  "z-50 min-w-56 rounded-lg border bg-background p-1 text-sm shadow-lg outline-none data-[ending-style]:opacity-0 data-[starting-style]:opacity-0";
const item =
  "flex min-h-11 cursor-default items-center gap-2 rounded-md px-3 outline-none select-none data-[highlighted]:bg-muted sm:min-h-9";

type Place = { org?: Organization | undefined; region: boolean };

function initials(name: string): string {
  return name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((w) => w[0]?.toUpperCase())
    .join("");
}

/** What this person may open here: the organization's sections, and the region's pages for platform owners. */
function menuFor(me: NonNullable<Me>, place: Place) {
  return { sections: allowedMenu(permissionsIn(place.org)), region: me.platform_owner ? REGION_MENU : [] };
}

function NavLink({ to, item: entry }: { to: string; item: MenuItem }) {
  const { t } = useTranslation();
  const Icon = entry.icon;
  return (
    <Link
      to={to}
      className="flex min-h-11 items-center gap-3 rounded-md px-3 text-sm hover:bg-muted sm:min-h-9"
      activeProps={{ className: "bg-muted font-medium", "aria-current": "page" }}
    >
      <Icon className="size-4 shrink-0" aria-hidden />
      {t(`menu.${entry.key}`)}
    </Link>
  );
}

function OrganizationSwitch({ me, current }: { me: NonNullable<Me>; current: Organization | undefined }) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const name = current?.name ?? t("menu.region");
  return (
    <Menu.Root>
      <Menu.Trigger className="flex min-h-11 w-full items-center gap-3 rounded-md px-2 text-start hover:bg-muted">
        <Logo className="size-8 shrink-0" />
        <span className="grid min-w-0 flex-1">
          <span className="truncate text-sm font-semibold">{name}</span>
          <span className="truncate text-xs text-muted-foreground">{t("product")}</span>
        </span>
        <span className="sr-only">{t("frame.switchOrganization")}</span>
        <ChevronsUpDown className="size-4 text-muted-foreground" aria-hidden />
      </Menu.Trigger>
      <Menu.Portal>
        <Menu.Positioner sideOffset={4} align="start" className="z-50">
          <Menu.Popup className={popup}>
            <Menu.Group>
              <Menu.GroupLabel className="px-3 py-1.5 text-xs text-muted-foreground">
                {t("frame.organization")}
              </Menu.GroupLabel>
              {me.organizations.map((o) => (
                <Menu.Item
                  key={o.id}
                  className={cn(item, o.id === current?.id && "font-medium")}
                  onClick={() => {
                    lastOrganization.set(o.id);
                    void navigate({ to: "/organizations/$org", params: { org: o.id } });
                  }}
                >
                  {o.name}
                </Menu.Item>
              ))}
              {me.platform_owner && (
                <Menu.Item className={item} onClick={() => void navigate({ to: "/region" })}>
                  {t("menu.region")}
                </Menu.Item>
              )}
            </Menu.Group>
          </Menu.Popup>
        </Menu.Positioner>
      </Menu.Portal>
    </Menu.Root>
  );
}

function Navigation({ me, place }: { me: NonNullable<Me>; place: Place }) {
  const { t } = useTranslation();
  const { sections, region } = menuFor(me, place);
  const org = place.org?.id;
  return (
    <nav aria-label={t("frame.mainMenu")} className="grid gap-6">
      {org &&
        sections.map((s) => (
          <div key={s.key} className="grid gap-1">
            <h2 className="px-3 text-xs font-medium text-muted-foreground">{t(`menu.${s.key}`)}</h2>
            {s.items.map((i) => (
              <NavLink key={i.key} to={`/organizations/${org}/${i.key}`} item={i} />
            ))}
          </div>
        ))}
      {place.region && region.length > 0 && (
        <div className="grid gap-1">
          <h2 className="px-3 text-xs font-medium text-muted-foreground">{t("menu.region")}</h2>
          {region.map((i) => (
            <NavLink key={i.key} to={`/region/${i.key}`} item={i} />
          ))}
        </div>
      )}
    </nav>
  );
}

function Notifications() {
  const { t } = useTranslation();
  return (
    <Popover.Root>
      <Popover.Trigger
        className="inline-flex size-11 items-center justify-center rounded-md hover:bg-muted sm:size-9"
        aria-label={t("frame.notifications")}
      >
        <Bell className="size-4" aria-hidden />
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Positioner sideOffset={4} align="end" className="z-50">
          <Popover.Popup className={cn(popup, "w-72 p-4")}>
            <Popover.Title className="font-medium">{t("frame.notifications")}</Popover.Title>
            <Popover.Description className="mt-1 text-muted-foreground">
              {t("frame.noNotifications")}
            </Popover.Description>
          </Popover.Popup>
        </Popover.Positioner>
      </Popover.Portal>
    </Popover.Root>
  );
}

function AccountMenu({ me }: { me: NonNullable<Me> }) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const [theme, setTheme] = useState<Theme>(savedTheme);
  return (
    <Menu.Root>
      <Menu.Trigger className="inline-flex size-11 items-center justify-center rounded-full bg-primary text-xs font-semibold text-primary-foreground sm:size-9">
        <span aria-hidden>{initials(me.user.display_name)}</span>
        <span className="sr-only">{t("frame.account")}</span>
      </Menu.Trigger>
      <Menu.Portal>
        <Menu.Positioner sideOffset={4} align="end" className="z-50">
          <Menu.Popup className={popup}>
            <div className="px-3 py-2">
              <p className="font-medium">{me.user.display_name}</p>
              <p className="text-xs text-muted-foreground">{me.user.contact_email}</p>
            </div>
            <Menu.Separator className="my-1 h-px bg-border" />
            <Menu.Item className={item} onClick={() => void navigate({ to: "/account" })}>
              {t("frame.myAccount")}
            </Menu.Item>
            <Menu.Separator className="my-1 h-px bg-border" />
            <Menu.Group>
              <Menu.GroupLabel className="px-3 py-1.5 text-xs text-muted-foreground">
                {t("frame.theme")}
              </Menu.GroupLabel>
              <Menu.RadioGroup
                value={theme}
                onValueChange={(value: Theme) => {
                  setTheme(value);
                  applyTheme(value);
                }}
              >
                {(["system", "light", "dark"] as const).map((v) => (
                  <Menu.RadioItem key={v} value={v} className={item} closeOnClick>
                    <span className="inline-flex size-4 items-center justify-center" aria-hidden>
                      <Menu.RadioItemIndicator className="size-2 rounded-full bg-foreground" />
                    </span>
                    {t(`frame.themes.${v}`)}
                  </Menu.RadioItem>
                ))}
              </Menu.RadioGroup>
            </Menu.Group>
            <Menu.Separator className="my-1 h-px bg-border" />
            <Menu.Item className={item} onClick={() => void signOut()}>
              {t("frame.signOut")}
            </Menu.Item>
          </Menu.Popup>
        </Menu.Positioner>
      </Menu.Portal>
    </Menu.Root>
  );
}

/** Which stand-ins this copy still uses, for administrators only, as decided in step 1.12. */
function TrialNotice({ me, place }: { me: NonNullable<Me>; place: Place }) {
  const { t } = useTranslation();
  const admin =
    me.platform_owner || me.organizations.some((o) => o.permissions.includes("organization.manage"));
  const standIns = useStandIns(admin).data?.stand_ins ?? [];
  if (!admin || standIns.length === 0 || (!place.region && !place.org)) return null;
  return (
    <aside
      aria-labelledby="trial-title"
      className="mb-6 grid gap-1 rounded-lg border border-s-4 border-s-foreground p-4 text-sm"
    >
      <h2 id="trial-title" className="font-semibold">
        {t("trial.title")}
      </h2>
      <p className="text-muted-foreground">{t("trial.intro")}</p>
      <ul className="list-disc ps-5">
        {standIns.map((s) => (
          <li key={s}>{t(`trial.${s}`)}</li>
        ))}
      </ul>
    </aside>
  );
}

function searchPages(me: NonNullable<Me>, place: Place, t: TFunction): SearchPage[] {
  const { sections, region } = menuFor(me, place);
  const org = place.org?.id;
  const pages: SearchPage[] = [];
  if (org) {
    for (const s of sections) {
      for (const i of s.items) {
        pages.push({
          to: `/organizations/${org}/${i.key}`,
          title: t(`menu.${i.key}`),
          group: t(`menu.${s.key}`),
        });
      }
    }
  }
  if (place.region) {
    for (const i of region)
      pages.push({ to: `/region/${i.key}`, title: t(`menu.${i.key}`), group: t("menu.region") });
  }
  pages.push({ to: "/account", title: t("frame.myAccount"), group: t("frame.account") });
  return pages;
}

/** Every signed-in page sits in this frame. On a phone the menu opens from the top, at the end of the bar. */
export function AppShell({
  me,
  place,
  children,
}: {
  me: NonNullable<Me>;
  place: Place;
  children: ReactNode;
}) {
  const { t } = useTranslation();
  const region = useRegion();
  const [menuOpen, setMenuOpen] = useState(false);
  const [searchOpen, setSearchOpen] = useState(false);

  useEffect(() => keepSignedIn(), []);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setSearchOpen(true);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const sidebar = (
    <div className="grid gap-6">
      <OrganizationSwitch me={me} current={place.org} />
      <Navigation me={me} place={place} />
    </div>
  );

  return (
    <div className="min-h-dvh lg:grid lg:grid-cols-[16rem_1fr]">
      <a
        href="#content"
        className="sr-only focus:not-sr-only focus:fixed focus:start-2 focus:top-2 focus:z-50 focus:rounded-md focus:bg-background focus:p-2"
      >
        {t("frame.skip")}
      </a>
      <aside className="hidden border-e bg-sidebar p-3 lg:block">{sidebar}</aside>
      <div className="flex min-w-0 flex-col">
        <header className="flex min-h-14 items-center gap-2 border-b px-4">
          <div className="lg:hidden">
            <Logo className="size-8" />
          </div>
          <button
            type="button"
            onClick={() => setSearchOpen(true)}
            className="hidden min-h-9 w-full max-w-sm items-center gap-2 rounded-md border px-3 text-sm text-muted-foreground hover:bg-muted sm:flex"
          >
            <Search className="size-4" aria-hidden />
            <span className="flex-1 text-start">{t("frame.search")}</span>
            <kbd className="font-mono text-xs">{t("frame.searchShortcut")}</kbd>
          </button>
          <div className="ms-auto flex items-center gap-1">
            {region && <RegionBadge region={region} className="me-2" />}
            <Button
              variant="ghost"
              size="icon"
              className="sm:hidden"
              onClick={() => setSearchOpen(true)}
              aria-label={t("frame.search")}
            >
              <Search aria-hidden />
            </Button>
            <Notifications />
            <AccountMenu me={me} />
            <Button
              variant="ghost"
              size="icon"
              className="lg:hidden"
              onClick={() => setMenuOpen(true)}
              aria-label={t("common.showMenu")}
            >
              <MenuIcon aria-hidden />
            </Button>
          </div>
        </header>
        <main id="content" className="w-full max-w-6xl flex-1 p-4 sm:p-8">
          <TrialNotice me={me} place={place} />
          {children}
        </main>
      </div>
      <Dialog open={menuOpen} onOpenChange={setMenuOpen} title={t("frame.mainMenu")}>
        <div onClickCapture={(e) => (e.target as HTMLElement).closest("a") && setMenuOpen(false)}>
          {sidebar}
        </div>
      </Dialog>
      <SearchDialog open={searchOpen} onOpenChange={setSearchOpen} pages={searchPages(me, place, t)} />
    </div>
  );
}
