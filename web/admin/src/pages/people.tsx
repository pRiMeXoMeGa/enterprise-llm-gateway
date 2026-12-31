import { useInfiniteQuery, useMutation, useQuery } from "@tanstack/react-query";
import { Plus, Search } from "lucide-react";
import { type FormEvent, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, call, callVersioned } from "@/api/client";
import {
  type Me,
  type Member,
  type Organization,
  type Project,
  refreshOrg,
  useProjects,
  useTeams,
} from "@/api/queries";
import { useConfirmed } from "@/components/confirm";
import { DataTable } from "@/components/data-table";
import { Badge, PageHeader, SidePanel, Switch } from "@/components/page";
import { Empty, Failed, FormMessage, Loading } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Field } from "@/components/ui/field";
import { Input, NativeSelect } from "@/components/ui/input";
import { ChangedMeanwhile, useVersionedForm } from "@/components/versioned";
import { localDay, useDates } from "@/lib/dates";
import { isRole, PROJECT_ROLES, type Role, rolesToGive } from "@/lib/roles";

type Status = "" | "waiting" | "active" | "suspended";

/** The name of a role, and the project it counts in. */
function useRoleText(projects: Project[]) {
  const { t } = useTranslation();
  return (role: { role_code: string; project_id?: string | null }) => {
    const name = isRole(role.role_code) ? t(`roles.${role.role_code}.name`) : t("people.promptReader");
    const project = projects.find((p) => p.id === role.project_id)?.name;
    return project ? t("people.roleIn", { role: name, project }) : name;
  };
}

function useMembers(org: string, search: string, status: Status) {
  return useInfiniteQuery({
    queryKey: ["org", org, "members", search, status],
    initialPageParam: "",
    queryFn: ({ pageParam }) =>
      call(
        api.GET("/organizations/{organization_id}/members", {
          params: {
            path: { organization_id: org },
            query: {
              limit: 50,
              ...(pageParam ? { cursor: pageParam } : {}),
              ...(search ? { search } : {}),
              ...(status ? { status } : {}),
            },
          },
        }),
      ),
    getNextPageParam: (last) => last.next_cursor ?? undefined,
  });
}

/** Invitations sent and not yet used, cancelled or run out. */
function useOpenInvitations(org: string) {
  return useQuery({
    queryKey: ["org", org, "invitations"],
    queryFn: async () => {
      const found = await call(
        api.GET("/organizations/{organization_id}/invitations", {
          params: { path: { organization_id: org }, query: { limit: 200 } },
        }),
      );
      const now = Date.now();
      return found.items.filter(
        (i) => !i.accepted_at && !i.cancelled_at && new Date(i.expires_at).getTime() > now,
      );
    },
  });
}

export function PeoplePage({ me, org }: { me: NonNullable<Me>; org: Organization }) {
  const { t } = useTranslation();
  const { day } = useDates();
  const canManage = org.permissions.includes("members.manage");
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState<Status>("");
  const [chosen, setChosen] = useState<string | null>(null);
  const [inviting, setInviting] = useState(false);
  const members = useMembers(org.id, search.trim(), status);
  const invitations = useOpenInvitations(org.id);
  const projects = useProjects(org.id).data ?? [];
  const roleText = useRoleText(projects);
  const [confirmed, confirmDialog] = useConfirmed();
  const withdraw = useMutation({
    mutationFn: (id: string) =>
      confirmed(() =>
        call(
          api.DELETE("/organizations/{organization_id}/invitations/{invitation_id}", {
            params: { path: { organization_id: org.id, invitation_id: id } },
          }),
        ),
      ),
    onSuccess: () => refreshOrg(org.id, "invitations"),
  });

  const rows = members.data?.pages.flatMap((p) => p.items) ?? [];
  const person = rows.find((m) => m.user_id === chosen);
  const worksIn = (m: Member) =>
    m.roles.some((r) => !r.project_id && r.role_code !== "prompt_reader")
      ? t("people.allProjects")
      : [...new Set(m.roles.map((r) => projects.find((p) => p.id === r.project_id)?.name))]
          .filter(Boolean)
          .join(", ") || t("people.noProject");

  return (
    <div className="grid gap-6">
      <PageHeader
        title={t("people.title")}
        text={t("people.intro", { organization: org.name })}
        actions={
          canManage && (
            <Button variant="main" onClick={() => setInviting(true)}>
              <Plus aria-hidden />
              {t("people.invite")}
            </Button>
          )
        }
      />
      <div className="grid gap-6 lg:grid-cols-[1fr_22rem]">
        <div className="grid content-start gap-4">
          <div className="flex flex-wrap items-end gap-3">
            <Field label={t("people.search")} className="min-w-56 flex-1">
              {(control) => (
                <div className="relative">
                  <Search
                    className="pointer-events-none absolute start-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground"
                    aria-hidden
                  />
                  <Input
                    {...control}
                    type="search"
                    className="ps-9"
                    value={search}
                    onChange={(e) => setSearch(e.target.value)}
                  />
                </div>
              )}
            </Field>
            <Field label={t("people.status")}>
              {(control) => (
                <NativeSelect
                  {...control}
                  value={status}
                  onChange={(e) => setStatus(e.target.value as Status)}
                >
                  <option value="">{t("people.everyone")}</option>
                  <option value="waiting">{t("people.states.waiting")}</option>
                  <option value="active">{t("people.states.active")}</option>
                  <option value="suspended">{t("people.states.suspended")}</option>
                </NativeSelect>
              )}
            </Field>
          </div>
          {members.isPending ? (
            <Loading />
          ) : members.isError ? (
            <Failed error={members.error} onRetry={() => void members.refetch()} />
          ) : rows.length === 0 ? (
            <Empty title={t("people.nobody")} />
          ) : (
            <DataTable
              caption={t("people.title")}
              rows={rows}
              rowKey={(m) => m.user_id}
              columns={[
                {
                  key: "person",
                  title: t("people.person"),
                  cell: (m) => (
                    <button
                      type="button"
                      onClick={() => setChosen(m.user_id)}
                      aria-pressed={m.user_id === chosen}
                      className="grid text-start underline-offset-4 hover:underline"
                    >
                      <span className="font-medium">{m.display_name}</span>
                      <span className="text-muted-foreground">{m.contact_email}</span>
                    </button>
                  ),
                },
                {
                  key: "role",
                  title: t("people.role"),
                  cell: (m) =>
                    m.roles.length ? m.roles.map((r) => roleText(r)).join(", ") : t("people.noRole"),
                },
                { key: "works", title: t("people.worksIn"), cell: worksIn },
                {
                  key: "active",
                  title: t("people.lastActive"),
                  cell: (m) =>
                    m.status === "active" ? (
                      m.last_seen_at ? (
                        day(m.last_seen_at)
                      ) : (
                        t("people.never")
                      )
                    ) : (
                      <Badge tone={m.status === "suspended" ? "stop" : "quiet"}>
                        {t(`people.states.${m.status === "removed" ? "suspended" : m.status}`)}
                      </Badge>
                    ),
                },
              ]}
            />
          )}
          {members.hasNextPage && (
            <div>
              <Button onClick={() => void members.fetchNextPage()} disabled={members.isFetchingNextPage}>
                {t("common.showMore")}
              </Button>
            </div>
          )}
          {(invitations.data?.length ?? 0) > 0 && (
            <section aria-labelledby="open-invitations" className="grid gap-3">
              <h2 id="open-invitations" className="font-semibold">
                {t("people.invitations")}
              </h2>
              <DataTable
                caption={t("people.invitations")}
                rows={invitations.data ?? []}
                rowKey={(i) => i.id}
                columns={[
                  { key: "email", title: t("common.email"), cell: (i) => i.email },
                  { key: "role", title: t("people.role"), cell: (i) => roleText(i) },
                  {
                    key: "until",
                    title: t("people.state"),
                    cell: (i) => <Badge>{t("people.invitedUntil", { date: day(i.expires_at) })}</Badge>,
                  },
                ]}
                actions={
                  canManage
                    ? (i) => (
                        <Button variant="ghost" onClick={() => withdraw.mutate(i.id)}>
                          {t("people.withdraw")}
                        </Button>
                      )
                    : undefined
                }
              />
              <FormMessage error={withdraw.error} />
            </section>
          )}
        </div>
        {person ? (
          <PersonPanel
            key={person.user_id}
            me={me}
            org={org}
            person={person}
            projects={projects}
            canManage={canManage}
          />
        ) : (
          <p className="text-sm text-muted-foreground">{t("people.choose")}</p>
        )}
      </div>
      {canManage && (
        <InviteDialog me={me} org={org} projects={projects} open={inviting} onOpenChange={setInviting} />
      )}
      {confirmDialog}
    </div>
  );
}

/** Explains a role where it is chosen, as docs/screens.md asks. */
function RoleChoice({
  roles,
  value,
  onChange,
}: {
  roles: Role[];
  value: Role | "";
  onChange: (role: Role) => void;
}) {
  const { t } = useTranslation();
  return (
    <fieldset className="grid gap-2">
      <legend className="mb-1 text-sm font-medium">{t("people.role")}</legend>
      {roles.map((role) => (
        <label
          key={role}
          className="flex cursor-pointer items-start gap-3 rounded-md border p-3 has-[:checked]:border-foreground"
        >
          <input
            type="radio"
            name="role"
            value={role}
            checked={value === role}
            onChange={() => onChange(role)}
            className="mt-1 size-4 accent-current"
          />
          <span className="grid">
            <span className="text-sm font-medium">{t(`roles.${role}.name`)}</span>
            <span className="text-sm text-muted-foreground">{t(`roles.${role}.text`)}</span>
          </span>
        </label>
      ))}
    </fieldset>
  );
}

function ProjectChoice({
  projects,
  value,
  onChange,
  error,
}: {
  projects: Project[];
  value: string;
  onChange: (id: string) => void;
  error?: string | undefined;
}) {
  const { t } = useTranslation();
  return (
    <Field label={t("people.project")} error={error}>
      {(control) => (
        <NativeSelect {...control} value={value} onChange={(e) => onChange(e.target.value)}>
          <option value="">{t("people.chooseProject")}</option>
          {projects
            .filter((p) => p.status === "active")
            .map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
        </NativeSelect>
      )}
    </Field>
  );
}

function PersonPanel({
  me,
  org,
  person,
  projects,
  canManage,
}: {
  me: NonNullable<Me>;
  org: Organization;
  person: Member;
  projects: Project[];
  canManage: boolean;
}) {
  const { t } = useTranslation();
  const { day } = useDates();
  const roleText = useRoleText(projects);
  const [confirmed, confirmDialog] = useConfirmed();
  const path = { organization_id: org.id, user_id: person.user_id };
  const mainRoles = person.roles.filter((r) => r.role_code !== "prompt_reader");
  const reader = person.roles.find((r) => r.role_code === "prompt_reader");
  // The role the form changes: the first one, then the one it gave.
  const [editingId, setEditingId] = useState(mainRoles[0]?.id ?? "");
  const first = mainRoles.find((r) => r.id === editingId) ?? mainRoles[0];
  const [role, setRole] = useState<Role | "">(first && isRole(first.role_code) ? first.role_code : "");
  const [project, setProject] = useState(first?.project_id ?? "");
  const [reading, setReading] = useState({ open: false, until: "", reason: "" });
  const [removing, setRemoving] = useState(false);
  const needsProject = role !== "" && PROJECT_ROLES.includes(role);
  const self = person.user_id === me.user.id;

  const status = useVersionedForm({
    queryKey: ["org", org.id, "member", person.user_id],
    read: () =>
      callVersioned(api.GET("/organizations/{organization_id}/members/{user_id}", { params: { path } })),
    save: (changes, etag) =>
      confirmed(() =>
        callVersioned(
          api.PATCH("/organizations/{organization_id}/members/{user_id}", {
            params: { path, header: { "If-Match": etag } },
            body: { status: changes.status === "suspended" ? "suspended" : "active" },
          }),
        ),
      ),
    onSaved: () => refreshOrg(org.id, "members"),
  });
  const done = () => refreshOrg(org.id, "members");
  const give = (body: {
    role_code: string;
    project_id?: string | null;
    expires_at?: string;
    reason?: string;
  }) =>
    confirmed(() =>
      call(
        api.POST("/organizations/{organization_id}/role-assignments", {
          params: { path: { organization_id: org.id } },
          body: { user_id: person.user_id, ...body } as never,
        }),
      ),
    );
  const take = (id: string) =>
    confirmed(() =>
      call(
        api.DELETE("/organizations/{organization_id}/role-assignments/{role_assignment_id}", {
          params: { path: { organization_id: org.id, role_assignment_id: id } },
        }),
      ),
    );
  // The form changes one role, the first: it gives the new one, then takes that one away, so an organization is
  // never left without an admin in between. Other roles stay, and each can be taken away by itself. Roles that
  // come from Microsoft stay too: Microsoft decides those. Whatever happens, the list shows what the server has.
  const chosen = { role_code: role, project_id: needsProject ? project : null };
  const unchanged =
    role === "" || (first?.role_code === role && (first.project_id ?? null) === chosen.project_id);
  const changeRole = useMutation({
    mutationFn: async () => {
      if (unchanged || !role) return;
      const held = mainRoles.find(
        (r) => r.role_code === role && (r.project_id ?? null) === chosen.project_id,
      );
      const kept = held ?? (await give({ role_code: role, project_id: chosen.project_id }));
      setEditingId(kept.id);
      if (first && !first.from_microsoft) await take(first.id);
    },
    onSettled: done,
  });
  const takeRole = useMutation({ mutationFn: take, onSettled: done });
  const promptReader = useMutation({
    mutationFn: async (on: boolean) => {
      if (on) {
        await give({
          role_code: "prompt_reader",
          expires_at: new Date(`${reading.until}T23:59:59`).toISOString(),
          reason: reading.reason.trim(),
        });
      } else if (reader) await take(reader.id);
    },
    onSuccess: () => {
      setReading({ open: false, until: "", reason: "" });
      return done();
    },
  });
  const signOut = useMutation({
    mutationFn: () =>
      call(
        api.POST("/organizations/{organization_id}/members/{user_id}/end-sessions", {
          params: { path },
        }),
      ),
  });
  const remove = useMutation({
    mutationFn: () =>
      confirmed(() =>
        call(api.DELETE("/organizations/{organization_id}/members/{user_id}", { params: { path } })),
      ),
    onSuccess: () => {
      setRemoving(false);
      return done();
    },
  });
  const current = status.values?.status ?? person.status;
  const is = {
    waiting: current === "waiting",
    active: current === "active",
    suspended: current === "suspended",
  };
  const latest = localDay(new Date(), 29);
  const today = localDay(new Date());

  return (
    <SidePanel title={person.display_name}>
      <div className="grid gap-1 text-sm">
        <span className="text-muted-foreground">{person.contact_email}</span>
        <span>
          <Badge tone={current === "active" ? "good" : current === "suspended" ? "stop" : "quiet"}>
            {t(`people.states.${current === "removed" ? "suspended" : current}`)}
          </Badge>
        </span>
      </div>
      {mainRoles.length > 0 && (
        <ul className="grid gap-1 text-sm" aria-label={t("people.currentRoles")}>
          {mainRoles.map((r) => (
            <li key={r.id}>
              {roleText(r)}
              {r.expires_at && ` · ${t("people.until", { date: day(r.expires_at) })}`}
              {r.from_microsoft && ` · ${t("people.fromMicrosoft")}`}
              {canManage && !self && !r.from_microsoft && mainRoles.length > 1 && (
                <Button
                  className="ms-2"
                  aria-label={`${t("people.takeAway")} ${roleText(r)}`}
                  onClick={() => takeRole.mutate(r.id)}
                  disabled={takeRole.isPending}
                >
                  {t("people.takeAway")}
                </Button>
              )}
            </li>
          ))}
        </ul>
      )}
      {canManage && !self && (
        <form
          className="grid gap-3"
          onSubmit={(e: FormEvent) => {
            e.preventDefault();
            if (role && (!needsProject || project)) changeRole.mutate();
          }}
        >
          <RoleChoice roles={rolesToGive(me.platform_owner)} value={role} onChange={setRole} />
          {needsProject && (
            <ProjectChoice
              projects={projects}
              value={project}
              onChange={setProject}
              error={project ? undefined : t("common.required")}
            />
          )}
          <FormMessage error={changeRole.error ?? takeRole.error} />
          {changeRole.isSuccess && (
            <p role="status" className="text-sm text-muted-foreground">
              {t("people.roleSaved")}
            </p>
          )}
          <div>
            <Button type="submit" variant="main" disabled={unchanged || changeRole.isPending}>
              {t("common.save")}
            </Button>
          </div>
        </form>
      )}
      {canManage && !self && (
        <div className="grid gap-3 border-t pt-4">
          <Switch
            label={t("people.mayReadPrompts")}
            detail={
              reader?.expires_at
                ? t("people.readsUntil", { date: day(reader.expires_at) })
                : t("people.mayReadPromptsText")
            }
            checked={Boolean(reader) || reading.open}
            disabled={promptReader.isPending}
            onChange={(on) => (on ? setReading({ ...reading, open: true }) : promptReader.mutate(false))}
          />
          {reading.open && !reader && (
            <form
              className="grid gap-3"
              onSubmit={(e: FormEvent) => {
                e.preventDefault();
                if (reading.until && reading.reason.trim()) promptReader.mutate(true);
              }}
            >
              <Field label={t("people.readUntil")} hint={t("people.readUntilHint")}>
                {(control) => (
                  <Input
                    {...control}
                    type="date"
                    required
                    min={today}
                    max={latest}
                    value={reading.until}
                    onChange={(e) => setReading({ ...reading, until: e.target.value })}
                  />
                )}
              </Field>
              <Field label={t("common.reason")} hint={t("people.reasonHint")}>
                {(control) => (
                  <Input
                    {...control}
                    required
                    maxLength={500}
                    value={reading.reason}
                    onChange={(e) => setReading({ ...reading, reason: e.target.value })}
                  />
                )}
              </Field>
              <div className="flex gap-2">
                <Button type="submit" disabled={promptReader.isPending}>
                  {t("people.allowReading")}
                </Button>
                <Button variant="ghost" onClick={() => setReading({ open: false, until: "", reason: "" })}>
                  {t("common.cancel")}
                </Button>
              </div>
            </form>
          )}
          <FormMessage error={promptReader.error} />
        </div>
      )}
      {status.newest && status.read && (
        <ChangedMeanwhile
          read={status.read}
          newest={status.newest}
          fields={["status"]}
          label={() => t("people.state")}
          show={(_, value) => t(`people.states.${value === "removed" ? "suspended" : (value as "active")}`)}
          onRetry={status.retry}
          onKeep={status.keepTheirs}
        />
      )}
      {canManage && !self && (
        <div className="flex flex-wrap gap-2 border-t pt-4">
          {is.waiting && (
            <Button variant="main" onClick={() => status.save({ status: "active" })} disabled={status.saving}>
              {t("people.approve")}
            </Button>
          )}
          <Button onClick={() => signOut.mutate()} disabled={signOut.isPending}>
            {t("people.signOutEverywhere")}
          </Button>
          {is.active && (
            <Button
              variant="ghost"
              onClick={() => status.save({ status: "suspended" })}
              disabled={status.saving}
            >
              {t("people.suspend")}
            </Button>
          )}
          {is.suspended && (
            <Button
              variant="ghost"
              onClick={() => status.save({ status: "active" })}
              disabled={status.saving}
            >
              {t("people.restore")}
            </Button>
          )}
          <Button variant="ghost" onClick={() => setRemoving(true)}>
            {t("people.remove")}
          </Button>
        </div>
      )}
      {signOut.isSuccess && (
        <p role="status" className="text-sm text-muted-foreground">
          {t("people.signedOut")}
        </p>
      )}
      <FormMessage error={status.error ?? signOut.error} />
      <Dialog
        open={removing}
        onOpenChange={setRemoving}
        title={t("people.removeTitle", { name: person.display_name })}
        description={t("people.removeText")}
      >
        <FormMessage error={remove.error} />
        <div className="flex gap-2">
          <Button variant="stop" onClick={() => remove.mutate()} disabled={remove.isPending}>
            {t("people.remove")}
          </Button>
          <Button onClick={() => setRemoving(false)}>{t("common.cancel")}</Button>
        </div>
      </Dialog>
      {confirmDialog}
    </SidePanel>
  );
}

/** One address on each line, or separated by commas. Each one counts once. */
export function addressesIn(text: string): string[] {
  return [
    ...new Set(
      text
        .split(/[\s,;]+/)
        .map((a) => a.trim().toLowerCase())
        .filter(Boolean),
    ),
  ];
}

function InviteDialog({
  me,
  org,
  projects,
  open,
  onOpenChange,
}: {
  me: NonNullable<Me>;
  org: Organization;
  projects: Project[];
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const { t } = useTranslation();
  const [confirmed, confirmDialog] = useConfirmed();
  const empty = { emails: "", role: "developer" as Role, project: "", team: "" };
  const [values, setValues] = useState(empty);
  const [tried, setTried] = useState(false);
  const teams = (useTeams(org.id).data ?? []).filter(
    (team) => team.project_id === values.project && team.status === "active",
  );
  const needsProject = PROJECT_ROLES.includes(values.role);
  const emails = addressesIn(values.emails);
  const wrong = emails.filter((a) => !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(a));
  const send = useMutation({
    mutationFn: () =>
      confirmed(() =>
        call(
          api.POST("/organizations/{organization_id}/invitations", {
            params: { path: { organization_id: org.id } },
            body: {
              emails,
              role_code: values.role,
              ...(needsProject ? { project_id: values.project } : {}),
              ...(needsProject && values.team ? { team_id: values.team } : {}),
            } as never,
          }),
        ),
      ),
    onSuccess: () => refreshOrg(org.id, "invitations"),
  });
  const emailError =
    emails.length === 0
      ? t("common.required")
      : wrong.length
        ? t("people.wrongAddress", { address: wrong[0] })
        : undefined;
  const submit = (e: FormEvent) => {
    e.preventDefault();
    setTried(true);
    if (!emailError && (!needsProject || values.project)) send.mutate();
  };
  const close = (next: boolean) => {
    onOpenChange(next);
    if (!next) {
      setValues(empty);
      setTried(false);
      send.reset();
    }
  };
  return (
    <Dialog
      open={open}
      onOpenChange={close}
      title={t("people.inviteTitle")}
      description={t("people.inviteText")}
    >
      {send.isSuccess ? (
        <div className="grid gap-4">
          <p role="status">{t("people.invited", { count: send.data.items.length })}</p>
          <div>
            <Button variant="main" onClick={() => close(false)}>
              {t("common.close")}
            </Button>
          </div>
        </div>
      ) : (
        <form onSubmit={submit} className="grid gap-4" noValidate>
          <Field
            label={t("people.addresses")}
            hint={t("people.addressesHint")}
            error={tried ? emailError : undefined}
          >
            {(control) => (
              <textarea
                {...control}
                rows={3}
                className="block w-full rounded-md border border-input bg-background px-3 py-2 text-base sm:text-sm"
                value={values.emails}
                onChange={(e) => setValues({ ...values, emails: e.target.value })}
              />
            )}
          </Field>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label={t("people.role")}>
              {(control) => (
                <NativeSelect
                  {...control}
                  value={values.role}
                  onChange={(e) => setValues({ ...values, role: e.target.value as Role })}
                >
                  {rolesToGive(me.platform_owner).map((r) => (
                    <option key={r} value={r}>
                      {t(`roles.${r}.name`)}
                    </option>
                  ))}
                </NativeSelect>
              )}
            </Field>
            {needsProject && (
              <ProjectChoice
                projects={projects}
                value={values.project}
                onChange={(project) => setValues({ ...values, project, team: "" })}
                error={tried && !values.project ? t("common.required") : undefined}
              />
            )}
          </div>
          {needsProject && values.project && (
            <Field label={t("people.team")} hint={t("people.teamHint")}>
              {(control) => (
                <NativeSelect
                  {...control}
                  value={values.team}
                  onChange={(e) => setValues({ ...values, team: e.target.value })}
                >
                  <option value="">{t("people.noTeam")}</option>
                  {teams.map((team) => (
                    <option key={team.id} value={team.id}>
                      {team.name}
                    </option>
                  ))}
                </NativeSelect>
              )}
            </Field>
          )}
          <p className="rounded-md bg-muted p-3 text-sm">{t(`roles.${values.role}.long`)}</p>
          <FormMessage error={send.error} />
          <div className="flex gap-2">
            <Button type="submit" variant="main" disabled={send.isPending}>
              {t("people.send")}
            </Button>
            <Button onClick={() => close(false)}>{t("common.cancel")}</Button>
          </div>
        </form>
      )}
      {confirmDialog}
    </Dialog>
  );
}
