import { useMutation, useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { Plus } from "lucide-react";
import { type FormEvent, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, call } from "@/api/client";
import {
  mayReadNames,
  type Organization,
  refreshOrg,
  teamMembersOf,
  useMemberNames,
  useProjects,
  useTeamMembers,
} from "@/api/queries";
import { DataTable } from "@/components/data-table";
import { Badge, PageHeader, SidePanel } from "@/components/page";
import { Failed, FormMessage, Loading, NoData } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { isArchived, mayManage, PersonChoice } from "./projects";

type Person = { user_id: string; is_lead: boolean };

export function TeamPage({ org, teamId }: { org: Organization; teamId: string }) {
  const { t } = useTranslation();
  const path = { organization_id: org.id, team_id: teamId };
  const team = useQuery({
    queryKey: ["org", org.id, "teams", teamId],
    queryFn: () => call(api.GET("/organizations/{organization_id}/teams/{team_id}", { params: { path } })),
  });
  const members = useTeamMembers(org.id, teamId);
  const names = useMemberNames(org).data ?? [];
  const hidden = !mayReadNames(org);
  const project = (useProjects(org.id).data ?? []).find((p) => p.id === team.data?.project_id);
  const [adding, setAdding] = useState(false);
  const [archiving, setArchiving] = useState(false);
  const [chosen, setChosen] = useState({ user: "", lead: false });
  const canEdit =
    Boolean(team.data && mayManage(org, team.data.project_id)) && team.data?.status === "active";

  // The whole list is sent each time: who is in the team, and who leads it. It is read again just before, and
  // only this person's change is made to it, so a change someone else made meanwhile stays.
  const replace = useMutation({
    mutationFn: async (change: (people: Person[]) => Person[]) => {
      const now = (await teamMembersOf(org.id, teamId)).map((m) => ({
        user_id: m.user_id,
        is_lead: m.is_lead,
      }));
      return call(
        api.PUT("/organizations/{organization_id}/teams/{team_id}/members", {
          params: { path },
          body: change(now),
        }),
      );
    },
    onSuccess: () => {
      setAdding(false);
      setChosen({ user: "", lead: false });
      return refreshOrg(org.id, "teams", teamId);
    },
  });
  const archive = useMutation({
    mutationFn: () =>
      call(api.DELETE("/organizations/{organization_id}/teams/{team_id}", { params: { path } })),
    onSuccess: () => {
      setArchiving(false);
      return refreshOrg(org.id, "teams");
    },
  });
  if (team.isPending || members.isPending) return <Loading />;
  if (team.isError) return <Failed error={team.error} onRetry={() => void team.refetch()} />;
  if (members.isError) return <Failed error={members.error} onRetry={() => void members.refetch()} />;
  const people: Person[] = members.data.map((m) => ({ user_id: m.user_id, is_lead: m.is_lead }));
  const nameOf = (id: string) =>
    hidden
      ? t("projects.namesHidden")
      : (names.find((n) => n.user_id === id)?.display_name ?? t("team.someone"));
  const add = (e: FormEvent) => {
    e.preventDefault();
    if (chosen.user)
      replace.mutate((now) => [
        ...now.filter((p) => p.user_id !== chosen.user),
        { user_id: chosen.user, is_lead: chosen.lead },
      ]);
  };

  return (
    <div className="grid gap-6">
      <PageHeader
        title={team.data.name}
        text={project ? t("team.partOf", { project: project.name }) : undefined}
        actions={isArchived(team.data) && <Badge>{t("projects.archived")}</Badge>}
      />
      <section aria-labelledby="team-budget" className="grid gap-2 rounded-lg border p-4">
        <h2 id="team-budget" className="font-semibold">
          {t("team.budget")}
        </h2>
        <p className="text-sm text-muted-foreground">{t("team.budgetLater")}</p>
      </section>
      <div className="grid gap-6 lg:grid-cols-[1fr_18rem]">
        <section aria-labelledby="team-people" className="grid content-start gap-3">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="grid gap-1">
              <h2 id="team-people" className="font-semibold">
                {t("team.whoUsed")}
              </h2>
              <p className="text-sm text-muted-foreground">{t("team.whoUsedText")}</p>
            </div>
            {canEdit && (
              <Button onClick={() => setAdding(true)}>
                <Plus aria-hidden />
                {t("team.add")}
              </Button>
            )}
          </div>
          {people.length === 0 ? (
            <p className="text-sm text-muted-foreground">{t("team.empty")}</p>
          ) : (
            <DataTable
              caption={t("team.whoUsed")}
              rows={people}
              rowKey={(p) => p.user_id}
              columns={[
                { key: "person", title: t("team.person"), cell: (p) => nameOf(p.user_id) },
                {
                  key: "role",
                  title: t("team.role"),
                  cell: (p) => (p.is_lead ? t("team.lead") : t("team.member")),
                },
                { key: "requests", title: t("projects.numbers.requests"), cell: () => <NoData /> },
                { key: "cost", title: t("projects.numbers.cost"), cell: () => <NoData /> },
              ]}
              actions={
                canEdit
                  ? (p) => (
                      <div className="flex justify-end gap-1">
                        <Button
                          variant="ghost"
                          onClick={() =>
                            replace.mutate((now) =>
                              now.map((x) => (x.user_id === p.user_id ? { ...x, is_lead: !p.is_lead } : x)),
                            )
                          }
                        >
                          {p.is_lead
                            ? t("team.notLead", { name: nameOf(p.user_id) })
                            : t("team.makeLead", { name: nameOf(p.user_id) })}
                        </Button>
                        <Button
                          variant="ghost"
                          onClick={() => replace.mutate((now) => now.filter((x) => x.user_id !== p.user_id))}
                        >
                          {t("team.takeOut", { name: nameOf(p.user_id) })}
                        </Button>
                      </div>
                    )
                  : undefined
              }
            />
          )}
          <FormMessage error={replace.error} />
        </section>
        <SidePanel title={t("team.limits")}>
          <p className="text-sm text-muted-foreground">{t("team.limitsLater")}</p>
        </SidePanel>
      </div>
      {canEdit && (
        <div className="border-t pt-4">
          <Button variant="stop" onClick={() => setArchiving(true)}>
            {t("team.archive")}
          </Button>
        </div>
      )}
      <Dialog open={adding} onOpenChange={setAdding} title={t("team.add")}>
        <form onSubmit={add} className="grid gap-4">
          <PersonChoice
            org={org}
            label={t("team.person")}
            value={chosen.user}
            onChange={(user) => setChosen({ ...chosen, user })}
          />
          <label className="flex items-center gap-3 text-sm">
            <input
              type="checkbox"
              className="size-4 accent-current"
              checked={chosen.lead}
              onChange={(e) => setChosen({ ...chosen, lead: e.target.checked })}
            />
            {t("team.asLead")}
          </label>
          <FormMessage error={replace.error} />
          <div className="flex gap-2">
            <Button type="submit" variant="main" disabled={!chosen.user || replace.isPending}>
              {t("team.add")}
            </Button>
            <Button onClick={() => setAdding(false)}>{t("common.cancel")}</Button>
          </div>
        </form>
      </Dialog>
      <Dialog
        open={archiving}
        onOpenChange={setArchiving}
        title={t("team.archiveTitle", { team: team.data.name })}
        description={t("team.archiveText", { count: people.length })}
      >
        <FormMessage error={archive.error} />
        <div className="flex gap-2">
          <Button variant="stop" onClick={() => archive.mutate()} disabled={archive.isPending}>
            {t("team.archive")}
          </Button>
          <Button onClick={() => setArchiving(false)}>{t("common.cancel")}</Button>
        </div>
      </Dialog>
      {project && (
        <p className="text-sm">
          <Link
            to="/organizations/$org/projects/$project"
            params={{ org: org.id, project: project.id }}
            className="underline underline-offset-4"
          >
            {t("team.toProject", { project: project.name })}
          </Link>
        </p>
      )}
    </div>
  );
}
