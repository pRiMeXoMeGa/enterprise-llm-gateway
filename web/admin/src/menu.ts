import {
  Activity,
  BadgeDollarSign,
  Bell,
  Blocks,
  Building2,
  ChartColumn,
  FolderKanban,
  Gauge,
  KeyRound,
  LayoutDashboard,
  type LucideIcon,
  MessageSquareText,
  OctagonX,
  ScrollText,
  Settings,
  ShieldCheck,
  UserCheck,
  Users,
  Wallet,
} from "lucide-react";

export type MenuItem = {
  /** The text name under "menu" in the language file, and the last part of the address. */
  key:
    | "overview"
    | "requests"
    | "reliability"
    | "cost"
    | "playground"
    | "people"
    | "projects"
    | "keys"
    | "accessRequests"
    | "models"
    | "budgets"
    | "alerts"
    | "stop"
    | "audit"
    | "settings"
    | "organizations"
    | "regionModels";
  icon: LucideIcon;
  /** The item shows when the person has any one of these. */
  anyOf: string[];
};

export type MenuSection = { key: "usage" | "access" | "control"; items: MenuItem[] };

// The menu shows only what a person may use, as docs/screens.md asks. Pages not built yet open a short notice.
export const ORGANIZATION_MENU: MenuSection[] = [
  {
    key: "usage",
    items: [
      { key: "overview", icon: LayoutDashboard, anyOf: ["usage.read", "cost.read"] },
      { key: "requests", icon: Activity, anyOf: ["usage.read"] },
      { key: "reliability", icon: Gauge, anyOf: ["usage.read"] },
      { key: "cost", icon: ChartColumn, anyOf: ["cost.read"] },
      { key: "playground", icon: MessageSquareText, anyOf: ["playground.use"] },
    ],
  },
  {
    key: "access",
    items: [
      { key: "people", icon: Users, anyOf: ["members.read"] },
      { key: "projects", icon: FolderKanban, anyOf: ["projects.read"] },
      { key: "keys", icon: KeyRound, anyOf: ["keys.read", "keys.manage_own"] },
      { key: "accessRequests", icon: UserCheck, anyOf: ["access_requests.read", "access_requests.create"] },
    ],
  },
  {
    key: "control",
    items: [
      { key: "models", icon: Blocks, anyOf: ["models.read"] },
      { key: "budgets", icon: Wallet, anyOf: ["budgets.read"] },
      { key: "alerts", icon: Bell, anyOf: ["alerts.read"] },
      { key: "stop", icon: OctagonX, anyOf: ["stops.read"] },
      { key: "audit", icon: ScrollText, anyOf: ["audit.read"] },
      { key: "settings", icon: Settings, anyOf: ["settings.read", "organization.manage"] },
    ],
  },
];

export const REGION_MENU: MenuItem[] = [
  { key: "organizations", icon: Building2, anyOf: [] },
  { key: "regionModels", icon: BadgeDollarSign, anyOf: [] },
];

export const ACCOUNT_ICON = ShieldCheck;

/** The sections and items this person may use, in the order of the design. */
export function allowedMenu(permissions: Set<string>): MenuSection[] {
  return ORGANIZATION_MENU.map((s) => ({
    ...s,
    items: s.items.filter((i) => i.anyOf.some((p) => permissions.has(p))),
  })).filter((s) => s.items.length > 0);
}
