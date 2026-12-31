import { useMutation } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { Plus } from "lucide-react";
import { type FormEvent, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, call } from "@/api/client";
import {
  type Me,
  mayReadNames,
  type Organization,
  type Project,
  refreshOrg,
  useMemberNames,
  useProjects,
  useTeams,
} from "@/api/queries";
import { Badge, PageHeader } from "@/components/page";
import { Empty, Failed, FormMessage, Loading, NoData } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Field } from "@/components/ui/field";
import { Input, NativeSelect } from "@/components/ui/input";

/** Whether this person may change this project: for the whole organization, or as its project admin. */
export function mayManage(org: Organization, project: string): boolean {
  const own = (org.project_permissions as Record<string, string[]>)[project] ?? [];
  return org.permissions.includes("projects.manage") || own.includes("projects.manage");
}

/** Archived projects and teams keep their usage, but take nothing new. */
export const isArchived = (record: { status: string }) => record.status === "archived";

const linkStyle = "font-medium underline underline-offset-4";

export function ProjectsPage({ me, org }: { me: NonNullable<Me>; org: Organization }) {
  const { t } = useTranslation();
  const projects = useProjects(org.id);
  const teams = useTeams(org.id).data ?? [];
  const [making, setMaking] = useState<"project" | "team" | null>(null);
  const canAddProject = org.permissions.includes("projects.manage");
  const manageable = (projects.data ?? []).filter((p) => p.status === "active" && mayManage(org, p.id));
  // Usage, cost and budgets come with later steps, so their places say "No data", never zero.
  const numbers = ["requests", "success", "cost", "budget", "used"] as const;
  return (
    <div className="grid gap-6">
      <PageHeader
        title={t("projects.title")}
        text={t("projects.intro", { organization: org.name })}
        actions={
          <>
            {manageable.length > 0 && (
              <Button onClick={() => setMaking("team")}>
                <Plus aria-hidden />
                {t("projects.newTeam")}
              </Button>
            )}
            {canAddProject && (
              <Button variant="main" onClick={() => setMaking("project")}>
                <Plus aria-hidden />
                {t("projects.newProject")}
              </Button>
            )}
          </>
        }
      />
      <section aria-labelledby="who-spent" className="grid gap-2 rounded-lg border p-4">
        <h2 id="who-spent" className="font-semibold">
          {t("projects.whoSpent")}
        </h2>
        <p className="text-sm text-muted-foreground">{t("projects.noUsageYet")}</p>
      </section>
      {projects.isPending ? (
        <Loading />
      ) : projects.isError ? (
        <Failed error={projects.error} onRetry={() => void projects.refetch()} />
      ) : projects.data.length === 0 ? (
        <Empty title={t("projects.none")}>{canAddProject && t("projects.noneText")}</Empty>
      ) : (
        <ul className="grid gap-3" aria-label={t("projects.title")}>
          {projects.data.map((p) => (
            <li key={p.id} className="overflow-hidden rounded-lg border">
              <div className="flex flex-wrap items-center justify-between gap-3 bg-muted/50 px-4 py-3">
                <div className="flex items-center gap-2">
                  <Link
                    to="/organizations/$org/projects/$project"
                    params={{ org: org.id, project: p.id }}
                    className={linkStyle}
                  >
                    {p.name}
                  </Link>
                  {isArchived(p) && <Badge>{t("projects.archived")}</Badge>}
                </div>
                <dl className="flex flex-wrap gap-x-6 gap-y-1 text-sm">
                  {numbers.map((n) => (
                    <div key={n} className="flex gap-2">
                      <dt className="text-muted-foreground">{t(`projects.numbers.${n}`)}</dt>
                      <dd>{n === "budget" ? t("projects.noBudget") : <NoData />}</dd>
                    </div>
                  ))}
                </dl>
              </div>
              <ul className="divide-y" aria-label={t("projects.teamsOf", { project: p.name })}>
                {teams
                  .filter((team) => team.project_id === p.id)
                  .map((team) => (
                    <li key={team.id} className="flex items-center gap-2 px-4 py-2 ps-8 text-sm">
                      <Link
                        to="/organizations/$org/teams/$team"
                        params={{ org: org.id, team: team.id }}
                        className="underline underline-offset-4"
                      >
                        {team.name}
                      </Link>
                      {isArchived(team) && <Badge>{t("projects.archived")}</Badge>}
                    </li>
                  ))}
              </ul>
            </li>
          ))}
        </ul>
      )}
      {canAddProject && (
        <NewProject
          me={me}
          org={org}
          open={making === "project"}
          onOpenChange={(o) => setMaking(o ? "project" : null)}
        />
      )}
      {manageable.length > 0 && (
        <NewTeam
          org={org}
          projects={manageable}
          open={making === "team"}
          onOpenChange={(o) => setMaking(o ? "team" : null)}
        />
      )}
    </div>
  );
}

/** One active person of the organization, from the short list of names. */
export function PersonChoice({
  org,
  label,
  hint,
  value,
  onChange,
  optional,
}: {
  org: Organization;
  label: string;
  hint?: string;
  value: string;
  onChange: (id: string) => void;
  optional?: string;
}) {
  const { t } = useTranslation();
  const names = useMemberNames(org).data ?? [];
  if (!mayReadNames(org))
    return (
      <div className="grid gap-2 text-sm">
        <span className="font-medium">{label}</span>
        <span className="text-muted-foreground">{t("projects.namesHidden")}</span>
      </div>
    );
  return (
    <Field label={label} hint={hint}>
      {(control) => (
        <NativeSelect {...control} value={value} onChange={(e) => onChange(e.target.value)}>
          <option value="">{optional ?? t("projects.choosePerson")}</option>
          {names.map((n) => (
            <option key={n.user_id} value={n.user_id}>
              {n.display_name}
            </option>
          ))}
        </NativeSelect>
      )}
    </Field>
  );
}

function NewProject({
  me,
  org,
  open,
  onOpenChange,
}: {
  me: NonNullable<Me>;
  org: Organization;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const { t } = useTranslation();
  const [name, setName] = useState("");
  const [owner, setOwner] = useState(me.user.id);
  const [tried, setTried] = useState(false);
  const create = useMutation({
    mutationFn: () =>
      call(
        api.POST("/organizations/{organization_id}/projects", {
          params: { path: { organization_id: org.id } },
          body: { name: name.trim(), owner_id: owner },
        }),
      ),
    onSuccess: () => {
      setName("");
      setTried(false);
      onOpenChange(false);
      return refreshOrg(org.id, "projects");
    },
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    setTried(true);
    if (name.trim() && owner) create.mutate();
  };
  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title={t("projects.newProject")}
      description={t("projects.newProjectText")}
    >
      <form onSubmit={submit} className="grid gap-4" noValidate>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label={t("common.name")} error={tried && !name.trim() ? t("common.required") : undefined}>
            {(control) => (
              <Input {...control} maxLength={200} value={name} onChange={(e) => setName(e.target.value)} />
            )}
          </Field>
          <PersonChoice org={org} label={t("projects.owner")} value={owner} onChange={setOwner} />
        </div>
        <p className="rounded-md bg-muted p-3 text-sm">{t("projects.notSaved")}</p>
        <FormMessage error={create.error} />
        <div className="flex gap-2">
          <Button type="submit" variant="main" disabled={create.isPending}>
            {t("projects.create")}
          </Button>
          <Button onClick={() => onOpenChange(false)}>{t("common.cancel")}</Button>
        </div>
      </form>
    </Dialog>
  );
}

function NewTeam({
  org,
  projects,
  open,
  onOpenChange,
}: {
  org: Organization;
  projects: Project[];
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const { t } = useTranslation();
  const names = useMemberNames(org).data ?? [];
  const empty = { name: "", project: projects[0]?.id ?? "", lead: "", members: [] as string[] };
  const [values, setValues] = useState(empty);
  const [tried, setTried] = useState(false);
  // The team first, then its people: a team without people is fine. When adding the people fails, trying again
  // adds them to the team already made, and does not make it twice.
  const made = useRef<{ id: string } | null>(null);
  useEffect(() => {
    if (!open) made.current = null; // a new dialog makes a new team
  }, [open]);
  const create = useMutation({
    mutationFn: async () => {
      made.current ??= await call(
        api.POST("/organizations/{organization_id}/teams", {
          params: { path: { organization_id: org.id } },
          body: { project_id: values.project, name: values.name.trim() },
        }),
      );
      const team = made.current;
      const people = [
        ...(values.lead ? [{ user_id: values.lead, is_lead: true }] : []),
        ...values.members.filter((m) => m !== values.lead).map((user_id) => ({ user_id, is_lead: false })),
      ];
      if (people.length)
        await call(
          api.PUT("/organizations/{organization_id}/teams/{team_id}/members", {
            params: { path: { organization_id: org.id, team_id: team.id } },
            body: people,
          }),
        );
      return team;
    },
    onSuccess: () => {
      made.current = null;
      setValues(empty);
      setTried(false);
      onOpenChange(false);
      return refreshOrg(org.id, "teams");
    },
    onError: () => refreshOrg(org.id, "teams"),
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    setTried(true);
    if (values.name.trim() && values.project) create.mutate();
  };
  const toggle = (id: string, on: boolean) =>
    setValues({ ...values, members: on ? [...values.members, id] : values.members.filter((m) => m !== id) });
  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title={t("projects.newTeam")}
      description={t("projects.newTeamText")}
    >
      <form onSubmit={submit} className="grid gap-4" noValidate>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field
            label={t("common.name")}
            error={tried && !values.name.trim() ? t("common.required") : undefined}
          >
            {(control) => (
              <Input
                {...control}
                maxLength={200}
                value={values.name}
                onChange={(e) => setValues({ ...values, name: e.target.value })}
              />
            )}
          </Field>
          <Field label={t("projects.project")}>
            {(control) => (
              <NativeSelect
                {...control}
                value={values.project}
                onChange={(e) => setValues({ ...values, project: e.target.value })}
              >
                {projects.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </NativeSelect>
            )}
          </Field>
        </div>
        <PersonChoice
          org={org}
          label={t("projects.lead")}
          hint={t("projects.leadHint")}
          optional={t("projects.noLead")}
          value={values.lead}
          onChange={(lead) => setValues({ ...values, lead })}
        />
        <fieldset className="grid gap-2">
          <legend className="mb-1 text-sm font-medium">{t("projects.otherMembers")}</legend>
          {names
            .filter((n) => n.user_id !== values.lead)
            .map((n) => (
              <label
                key={n.user_id}
                className="flex cursor-pointer items-center gap-3 rounded-md border p-3 text-sm"
              >
                <input
                  type="checkbox"
                  className="size-4 accent-current"
                  checked={values.members.includes(n.user_id)}
                  onChange={(e) => toggle(n.user_id, e.target.checked)}
                />
                <span className="grid">
                  <span className="font-medium">{n.display_name}</span>
                  <span className="text-muted-foreground">{n.contact_email}</span>
                </span>
              </label>
            ))}
        </fieldset>
        <FormMessage error={create.error} />
        <div className="flex gap-2">
          <Button type="submit" variant="main" disabled={create.isPending}>
            {t("projects.createTeam")}
          </Button>
          <Button onClick={() => onOpenChange(false)}>{t("common.cancel")}</Button>
        </div>
      </form>
    </Dialog>
  );
}
