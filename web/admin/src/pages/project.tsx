import { Link } from "@tanstack/react-router";
import { type FormEvent, useId, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, callVersioned } from "@/api/client";
import { type Organization, type Project, refreshOrg, useMemberNames, useTeams } from "@/api/queries";
import { Badge, PageHeader, Section } from "@/components/page";
import { Failed, FormMessage, Loading, NoData } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { ChangedMeanwhile, useVersionedForm } from "@/components/versioned";
import { isArchived, mayManage, PersonChoice } from "./projects";

const SAVING = ["off", "failed", "full"] as const;
const FIELDS = [
  "name",
  "owner_id",
  "content_logging",
  "content_retention_days",
  "default_max_output_tokens",
] as const;
type Shown = (typeof FIELDS)[number];

export function ProjectPage({ org, projectId }: { org: Organization; projectId: string }) {
  const { t } = useTranslation();
  const tabs = useId();
  const [tab, setTab] = useState<"usage" | "settings">("settings");
  const canEdit = mayManage(org, projectId);
  const names = useMemberNames(org.id).data ?? [];
  const teams = (useTeams(org.id).data ?? []).filter((team) => team.project_id === projectId);
  const path = { organization_id: org.id, project_id: projectId };
  const form = useVersionedForm<Project>({
    queryKey: ["org", org.id, "project", projectId],
    read: () =>
      callVersioned(api.GET("/organizations/{organization_id}/projects/{project_id}", { params: { path } })),
    save: async (changes, etag) => {
      const saved = await callVersioned(
        api.PATCH("/organizations/{organization_id}/projects/{project_id}", {
          params: { path, header: { "If-Match": etag } },
          body: Object.fromEntries(FIELDS.filter((f) => f in changes).map((f) => [f, changes[f]])),
        }),
      );
      await refreshOrg(org.id, "projects");
      return saved;
    },
  });
  if (form.query.isPending) return <Loading />;
  if (form.query.isError || !form.values)
    return <Failed error={form.query.error} onRetry={() => void form.query.refetch()} />;
  const v = form.values;
  const label = (field: Shown) => t(`project.fields.${field}`);
  const show = (field: Shown, value: unknown) =>
    field === "owner_id"
      ? (names.find((n) => n.user_id === value)?.display_name ?? String(value))
      : field === "content_logging"
        ? t(`project.saving.${value as "off"}.name`)
        : String(value);
  const saves = v.content_logging !== "off";
  const keptFor = (saving: string) =>
    saving === "off"
      ? t("project.saving.off.text")
      : t("project.deletedAfter", { count: v.content_retention_days });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (v.name.trim()) form.save();
  };
  const tab_ = (key: "usage" | "settings") => (
    <button
      type="button"
      role="tab"
      id={`${tabs}-${key}`}
      aria-selected={tab === key}
      aria-controls={
        tab === key ? (key === "settings" ? "project-settings" : `${tabs}-usage-panel`) : undefined
      }
      onClick={() => setTab(key)}
      className="-mb-px border-b-2 border-transparent px-1 py-2 text-sm font-medium aria-selected:border-foreground"
    >
      {t(`project.tabs.${key}`)}
    </button>
  );
  return (
    <div className="grid gap-6">
      <PageHeader
        title={form.read?.name ?? v.name}
        text={t("project.of", { organization: org.name })}
        actions={
          canEdit &&
          tab === "settings" && (
            <Button
              type="submit"
              form="project-settings"
              variant="main"
              disabled={form.saving || !form.dirty}
            >
              {t("common.saveChanges")}
            </Button>
          )
        }
      />
      <div role="tablist" className="flex gap-6 border-b">
        {tab_("usage")}
        {tab_("settings")}
      </div>
      {tab === "usage" ? (
        <div
          role="tabpanel"
          id={`${tabs}-usage-panel`}
          aria-labelledby={`${tabs}-usage`}
          className="grid gap-4"
        >
          <p className="text-sm text-muted-foreground">{t("projects.noUsageYet")}</p>
          <section aria-labelledby={`${tabs}-teams`} className="grid gap-2">
            <h2 id={`${tabs}-teams`} className="font-semibold">
              {t("project.teams")}
            </h2>
            {teams.length === 0 ? (
              <p className="text-sm text-muted-foreground">{t("project.noTeams")}</p>
            ) : (
              <ul className="grid gap-1">
                {teams.map((team) => (
                  <li key={team.id} className="flex items-center gap-3 text-sm">
                    <Link
                      to="/organizations/$org/teams/$team"
                      params={{ org: org.id, team: team.id }}
                      className="underline underline-offset-4"
                    >
                      {team.name}
                    </Link>
                    <NoData />
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>
      ) : (
        <form
          id="project-settings"
          role="tabpanel"
          aria-labelledby={`${tabs}-settings`}
          onSubmit={submit}
          noValidate
        >
          {form.newest && form.read && (
            <ChangedMeanwhile
              read={form.read}
              newest={form.newest}
              fields={[...FIELDS]}
              label={label}
              show={show}
              onRetry={form.retry}
              onKeep={form.keepTheirs}
            />
          )}
          <fieldset disabled={!canEdit} className="contents">
            <Section title={t("project.nameOwner")} text={t("project.nameOwnerText")}>
              <div className="grid gap-4 sm:grid-cols-2">
                <Field label={label("name")} error={v.name.trim() ? undefined : t("common.required")}>
                  {(control) => (
                    <Input
                      {...control}
                      maxLength={200}
                      value={v.name}
                      onChange={(e) => form.change({ name: e.target.value })}
                    />
                  )}
                </Field>
                <PersonChoice
                  org={org.id}
                  label={label("owner_id")}
                  value={v.owner_id}
                  onChange={(owner_id) => form.change({ owner_id })}
                />
              </div>
            </Section>
            <Section title={t("project.prompts")} text={t("project.promptsText")}>
              <fieldset className="grid gap-2">
                <legend className="sr-only">{label("content_logging")}</legend>
                {[...SAVING, ...(SAVING.includes(v.content_logging as "off") ? [] : [v.content_logging])].map(
                  (s) => (
                    <label
                      key={s}
                      className="flex cursor-pointer items-start gap-3 rounded-md border p-3 has-[:checked]:border-foreground"
                    >
                      <input
                        type="radio"
                        name="content_logging"
                        checked={v.content_logging === s}
                        onChange={() => form.change({ content_logging: s })}
                        className="mt-1 size-4 accent-current"
                      />
                      <span className="grid">
                        <span className="text-sm font-medium">{t(`project.saving.${s as "off"}.name`)}</span>
                        <span className="text-sm text-muted-foreground">{keptFor(s)}</span>
                      </span>
                    </label>
                  ),
                )}
              </fieldset>
              {saves && (
                <Field label={label("content_retention_days")} className="max-w-48">
                  {(control) => (
                    <Input
                      {...control}
                      type="number"
                      min={1}
                      max={3650}
                      value={v.content_retention_days}
                      onChange={(e) => form.change({ content_retention_days: Number(e.target.value) })}
                    />
                  )}
                </Field>
              )}
            </Section>
            <Section title={t("project.limits")} text={t("project.limitsText")}>
              <Field
                label={label("default_max_output_tokens")}
                hint={t("project.longestHint")}
                className="max-w-64"
              >
                {(control) => (
                  <Input
                    {...control}
                    type="number"
                    min={1}
                    max={1_000_000}
                    value={v.default_max_output_tokens}
                    onChange={(e) => form.change({ default_max_output_tokens: Number(e.target.value) })}
                  />
                )}
              </Field>
            </Section>
          </fieldset>
          <div className="grid gap-2 border-t pt-4">
            {form.saved && (
              <p role="status" className="text-sm text-muted-foreground">
                {t("common.saved")}
              </p>
            )}
            {isArchived(v) && <Badge>{t("projects.archived")}</Badge>}
            <FormMessage error={form.error} />
          </div>
        </form>
      )}
    </div>
  );
}
