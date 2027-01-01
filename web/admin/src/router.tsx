import { DirectionProvider } from "@base-ui/react/direction-provider";
import { QueryClientProvider } from "@tanstack/react-query";
import {
  createRootRoute,
  createRoute,
  createRouter,
  notFound,
  Outlet,
  redirect,
  useParams,
} from "@tanstack/react-router";
import { useTranslation } from "react-i18next";
import { ApiFailure } from "@/api/client";
import { type Me, menuIn, meQuery, type Organization, queryClient, useMe } from "@/api/queries";
import { AppShell } from "@/components/app-shell";
import { Failed, Loading } from "@/components/states";
import { useLanguage } from "@/i18n";
import { type MenuItem, ORGANIZATION_MENU, REGION_MENU } from "@/menu";
import { AccountPage } from "@/pages/account";
import { AuditPage } from "@/pages/audit";
import { AddModelPage, ModelDetailPage, mayAddModels } from "@/pages/catalog";
import { ForgotPasswordPage } from "@/pages/forgot-password";
import { ComingLater, NotFound, OrganizationHome, RegionHome } from "@/pages/home";
import { InvitationPage } from "@/pages/invitation";
import { KeysPage } from "@/pages/keys";
import { ModelsPage } from "@/pages/models";
import { NewPasswordPage } from "@/pages/new-password";
import { OrganizationsPage } from "@/pages/organizations";
import { PeoplePage } from "@/pages/people";
import { ProjectPage } from "@/pages/project";
import { ProjectsPage } from "@/pages/projects";
import { RegionModelsPage } from "@/pages/region-models";
import { SecondStepPage } from "@/pages/second-step";
import { SettingsPage } from "@/pages/settings";
import { ProtectAccountPage, SetupCodePage, SetupEmergencyPage, SetupPage } from "@/pages/setup";
import { SignInPage } from "@/pages/sign-in";
import { SignUpPage } from "@/pages/sign-up";
import { TeamPage } from "@/pages/team";
import { VerifyEmailPage } from "@/pages/verify-email";
import { WaitingPage } from "@/pages/waiting";
import { lastOrganization } from "@/session";

type ReturnTo = { return_to?: string };
const returnTo = (search: Record<string, unknown>): ReturnTo =>
  typeof search.return_to === "string" ? { return_to: search.return_to } : {};

function Root() {
  const me = useMe();
  useLanguage(me.data?.user.language);
  return <Outlet />;
}

const root = createRootRoute({ component: Root, notFoundComponent: NotFound });

/** The signed-in person, or the way to sign-in. A person who still needs an app is sent to add one. */
async function signedIn(href: string, setUp = false): Promise<NonNullable<Me>> {
  const me = await queryClient.ensureQueryData(meQuery);
  if (!me) throw redirect({ to: "/sign-in", search: { return_to: href } });
  if (me.second_step_needed && !setUp) throw redirect({ to: "/protect-account" });
  return me;
}

const open = <P extends string>(path: P, component: () => React.ReactNode) =>
  createRoute({ getParentRoute: () => root, path, component });

const signIn = createRoute({
  getParentRoute: () => root,
  path: "/sign-in",
  validateSearch: returnTo,
  component: function SignIn() {
    return <SignInPage returnTo={signIn.useSearch().return_to} />;
  },
});
const secondStep = createRoute({
  getParentRoute: () => root,
  path: "/sign-in/second-step",
  validateSearch: returnTo,
  component: function SecondStep() {
    return <SecondStepPage returnTo={secondStep.useSearch().return_to} />;
  },
});

const setupCode = createRoute({
  getParentRoute: () => root,
  path: "/setup/code",
  beforeLoad: ({ location }) => signedIn(location.href, true),
  component: SetupCodePage,
});
const setupEmergency = createRoute({
  getParentRoute: () => root,
  path: "/setup/emergency",
  beforeLoad: ({ location }) => signedIn(location.href),
  component: SetupEmergencyPage,
});
const protect = createRoute({
  getParentRoute: () => root,
  path: "/protect-account",
  beforeLoad: ({ location }) => signedIn(location.href, true),
  component: ProtectAccountPage,
});
const waiting = createRoute({
  getParentRoute: () => root,
  path: "/waiting",
  beforeLoad: ({ location }) => signedIn(location.href),
  component: WaitingPage,
});

// Every page in the frame needs a signed-in person.
const frame = createRoute({
  getParentRoute: () => root,
  id: "frame",
  beforeLoad: async ({ location }) => ({ me: await signedIn(location.href) }),
  component: Outlet,
});

function useSignedInMe(): NonNullable<Me> {
  const me = useMe().data;
  if (!me) throw redirect({ to: "/sign-in" });
  return me;
}

const start = createRoute({
  getParentRoute: () => frame,
  path: "/",
  beforeLoad: ({ context }) => {
    const { me } = context;
    const remembered = me.organizations.find((o) => o.id === lastOrganization.get()) ?? me.organizations[0];
    if (remembered) throw redirect({ to: "/organizations/$org", params: { org: remembered.id } });
    if (me.platform_owner) throw redirect({ to: "/region" });
    throw redirect({ to: "/waiting" });
  },
});

const account = createRoute({
  getParentRoute: () => frame,
  path: "/account",
  component: function Account() {
    const me = useSignedInMe();
    return (
      <AppShell
        me={me}
        place={{
          org: me.organizations.find((o) => o.id === lastOrganization.get()) ?? me.organizations[0],
          region: me.platform_owner,
        }}
      >
        <AccountPage me={me} />
      </AppShell>
    );
  },
});

const organization = createRoute({
  getParentRoute: () => frame,
  path: "/organizations/$org",
  beforeLoad: ({ context, params }) => {
    const found = context.me.organizations.find((o) => o.id === params.org);
    if (!found) throw notFound();
    lastOrganization.set(found.id);
    return { org: found };
  },
  component: Outlet,
});

function useOrganizationPlace() {
  const me = useSignedInMe();
  const { org } = useParams({ from: "/frame/organizations/$org" });
  return { me, org: me.organizations.find((o) => o.id === org) };
}

const organizationHome = createRoute({
  getParentRoute: () => organization,
  path: "/",
  component: function Home() {
    const { me, org } = useOrganizationPlace();
    if (!org) return <Loading />;
    return (
      <AppShell me={me} place={{ org, region: false }}>
        <OrganizationHome me={me} org={org} />
      </AppShell>
    );
  },
});

const PAGES = new Set(ORGANIZATION_MENU.flatMap((s) => s.items.map((i) => i.key)));

/** A page of the organization, or a short notice for one that a later step builds. A page outside the person's
 * menu says so: the server would refuse its data anyway. */
function OrganizationPageBody({
  me,
  org,
  page,
}: {
  me: NonNullable<Me>;
  org: Organization;
  page: MenuItem["key"];
}) {
  const { t } = useTranslation();
  const allowed = menuIn(org).some((s) => s.items.some((i) => i.key === page));
  if (!allowed) return <Failed error={new ApiFailure(403, "not_allowed")} />;
  switch (page) {
    case "people":
      return <PeoplePage me={me} org={org} />;
    case "projects":
      return <ProjectsPage me={me} org={org} />;
    case "audit":
      return <AuditPage org={org} />;
    case "keys":
      return <KeysPage me={me} org={org} />;
    case "models":
      return <ModelsPage me={me} org={org} />;
    case "settings":
      return <SettingsPage me={me} org={org} />;
    default:
      return <ComingLater title={t(`menu.${page}` as "menu.overview")} />;
  }
}

const organizationPage = createRoute({
  getParentRoute: () => organization,
  path: "$page",
  beforeLoad: ({ params }) => {
    if (!PAGES.has(params.page as never)) throw notFound();
  },
  component: function Page() {
    const { me, org } = useOrganizationPlace();
    const { page } = organizationPage.useParams();
    return (
      <AppShell me={me} place={{ org, region: false }}>
        {org ? <OrganizationPageBody me={me} org={org} page={page as MenuItem["key"]} /> : <Loading />}
      </AppShell>
    );
  },
});

const projectPage = createRoute({
  getParentRoute: () => organization,
  path: "projects/$project",
  component: function Project() {
    const { me, org } = useOrganizationPlace();
    const { project } = projectPage.useParams();
    return (
      <AppShell me={me} place={{ org, region: false }}>
        {org ? <ProjectPage key={project} org={org} projectId={project} /> : <Loading />}
      </AppShell>
    );
  },
});

const teamPage = createRoute({
  getParentRoute: () => organization,
  path: "teams/$team",
  component: function Team() {
    const { me, org } = useOrganizationPlace();
    const { team } = teamPage.useParams();
    return (
      <AppShell me={me} place={{ org, region: false }}>
        {org ? <TeamPage key={team} org={org} teamId={team} /> : <Loading />}
      </AppShell>
    );
  },
});

/** A page of the organization that needs a permission the person may not have. */
function allowedIn(org: Organization, page: MenuItem["key"]): boolean {
  return menuIn(org).some((s) => s.items.some((i) => i.key === page));
}

const addModelPage = createRoute({
  getParentRoute: () => organization,
  path: "models/add",
  component: function AddModel() {
    const { me, org } = useOrganizationPlace();
    return (
      <AppShell me={me} place={{ org, region: false }}>
        {!org ? (
          <Loading />
        ) : mayAddModels(org) ? (
          <AddModelPage me={me} org={org} />
        ) : (
          <Failed error={new ApiFailure(403, "not_allowed")} />
        )}
      </AppShell>
    );
  },
});

const modelPage = createRoute({
  getParentRoute: () => organization,
  path: "models/$deployment",
  component: function Model() {
    const { me, org } = useOrganizationPlace();
    const { deployment } = modelPage.useParams();
    return (
      <AppShell me={me} place={{ org, region: false }}>
        {!org ? (
          <Loading />
        ) : allowedIn(org, "models") ? (
          <ModelDetailPage key={deployment} me={me} org={org} deploymentId={deployment} />
        ) : (
          <Failed error={new ApiFailure(403, "not_allowed")} />
        )}
      </AppShell>
    );
  },
});

const region = createRoute({
  getParentRoute: () => frame,
  path: "/region",
  beforeLoad: ({ context }) => {
    if (!context.me.platform_owner) throw notFound();
  },
  component: Outlet,
});
const regionHome = createRoute({
  getParentRoute: () => region,
  path: "/",
  component: function Home() {
    const me = useSignedInMe();
    return (
      <AppShell me={me} place={{ region: true }}>
        <RegionHome me={me} />
      </AppShell>
    );
  },
});
const REGION_PAGES = new Set(REGION_MENU.map((i) => i.key));
const regionPage = createRoute({
  getParentRoute: () => region,
  path: "$page",
  beforeLoad: ({ params }) => {
    if (!REGION_PAGES.has(params.page as never)) throw notFound();
  },
  component: function Page() {
    const { t } = useTranslation();
    const me = useSignedInMe();
    const { page } = regionPage.useParams();
    return (
      <AppShell me={me} place={{ region: true }}>
        {page === "organizations" ? (
          <OrganizationsPage />
        ) : page === "regionModels" ? (
          <RegionModelsPage />
        ) : (
          <ComingLater title={t(`menu.${page}` as "menu.organizations")} />
        )}
      </AppShell>
    );
  },
});

const routes = root.addChildren([
  signIn,
  secondStep,
  open("/sign-up", SignUpPage),
  open("/verify-email", VerifyEmailPage),
  open("/forgot-password", ForgotPasswordPage),
  open("/reset-password", () => <NewPasswordPage first={false} />),
  open("/choose-password", () => <NewPasswordPage first />),
  open("/invitation", InvitationPage),
  open("/setup", SetupPage),
  setupCode,
  setupEmergency,
  protect,
  waiting,
  frame.addChildren([
    start,
    account,
    organization.addChildren([
      organizationHome,
      addModelPage,
      modelPage,
      organizationPage,
      projectPage,
      teamPage,
    ]),
    region.addChildren([regionHome, regionPage]),
  ]),
]);

export const router = createRouter({ routeTree: routes, defaultPendingComponent: () => <Loading /> });

declare module "@tanstack/react-router" {
  interface Register {
    router: typeof router;
  }
}

/** The data cache, and the page direction for Base UI's menus and dialogs. */
export function Providers({ children }: { children: React.ReactNode }) {
  const { i18n } = useTranslation();
  return (
    <QueryClientProvider client={queryClient}>
      <DirectionProvider direction={i18n.dir()}>{children}</DirectionProvider>
    </QueryClientProvider>
  );
}
