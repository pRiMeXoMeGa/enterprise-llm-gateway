import { useMutation, useQuery } from "@tanstack/react-query";
import { Check, Copy, Plus } from "lucide-react";
import { type FormEvent, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, call } from "@/api/client";
import {
  everyPage,
  type Me,
  type Organization,
  refreshOrg,
  teamMembersOf,
  useMemberNames,
  useProjects,
  useTeams,
} from "@/api/queries";
import type { components } from "@/api/schema";
import { useConfirmed } from "@/components/confirm";
import { DataTable } from "@/components/data-table";
import { Badge, PageHeader } from "@/components/page";
import { Empty, Failed, FormMessage, Loading } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Field } from "@/components/ui/field";
import { Input, NativeSelect } from "@/components/ui/input";
import { localDay, useDates } from "@/lib/dates";
import { useCatalog } from "./catalog";

type ApiKey = components["schemas"]["ApiKey"];
type Made = { key: string; record: ApiKey };

const MAKES = ["keys.manage", "keys.manage_own"];
const START_DAYS = 90;
const LONGEST_DAYS = 365;
const START_OVERLAP_HOURS = 24;

const holds = (org: Organization, project: string, permission: string) =>
  org.permissions.includes(permission) ||
  ((org.project_permissions as Record<string, string[]>)[project] ?? []).includes(permission);

/** Whether the person may make keys of their own in this project. Someone without a role here, such as a platform
 * owner who is not a member, has no keys of their own. */
export function mayMakeKeys(org: Organization, project: string): boolean {
  return org.roles.length > 0 && MAKES.some((p) => holds(org, project, p));
}

/** Whether the person may replace or revoke this key: any key of a project where they manage keys, or their own. */
export function mayChange(org: Organization, me: string, key: ApiKey): boolean {
  return (
    holds(org, key.project_id, "keys.manage") ||
    (key.user_id === me && holds(org, key.project_id, "keys.manage_own"))
  );
}

/** A key is in use, replaced and still working for a while, revoked, or past its end. */
export function stateOf(key: ApiKey, now = Date.now()): "active" | "replaced" | "revoked" | "ended" {
  if (key.revoked_at) return "revoked";
  if (Date.parse(key.expires_at) <= now) return "ended";
  return key.replaced_by ? "replaced" : "active";
}

export function KeysPage({ me, org }: { me: NonNullable<Me>; org: Organization }) {
  const { t } = useTranslation();
  const { day, moment } = useDates();
  const [confirmed, confirmDialog] = useConfirmed();
  const [making, setMaking] = useState(false);
  const [made, setMade] = useState<Made | null>(null);
  const [rotating, setRotating] = useState<ApiKey | null>(null);
  const [revoking, setRevoking] = useState<ApiKey | null>(null);
  const projects = useProjects(org.id).data ?? [];
  const names = useMemberNames(org).data ?? [];
  const path = { organization_id: org.id };
  const keys = useQuery({
    queryKey: ["org", org.id, "api-keys"],
    queryFn: () =>
      everyPage((cursor) =>
        call(
          api.GET("/organizations/{organization_id}/api-keys", {
            params: { path, query: { limit: 200, ...(cursor ? { cursor } : {}) } },
          }),
        ),
      ),
  });
  const makeable = projects.filter((p) => p.status === "active" && mayMakeKeys(org, p.id));
  const projectName = (id: string) => projects.find((p) => p.id === id)?.name ?? id;
  const owner = (k: ApiKey) =>
    k.service_account_id
      ? t("keys.serviceAccount")
      : (names.find((n) => n.user_id === k.user_id)?.display_name ?? t("keys.aPerson"));
  const revoke = useMutation({
    mutationFn: (k: ApiKey) =>
      confirmed(() =>
        call(
          api.DELETE("/organizations/{organization_id}/api-keys/{api_key_id}", {
            params: { path: { ...path, api_key_id: k.id } },
          }),
        ),
      ),
    onSuccess: () => {
      setRevoking(null);
      return refreshOrg(org.id, "api-keys");
    },
  });
  const tones = { active: "good", replaced: "quiet", revoked: "stop", ended: "quiet" } as const;

  return (
    <div className="grid gap-6">
      <PageHeader
        title={t("keys.title")}
        text={t("keys.intro")}
        actions={
          makeable.length > 0 && (
            <Button variant="main" onClick={() => setMaking(true)}>
              <Plus aria-hidden />
              {t("keys.new")}
            </Button>
          )
        }
      />
      {keys.isPending ? (
        <Loading />
      ) : keys.isError ? (
        <Failed error={keys.error} onRetry={() => void keys.refetch()} />
      ) : keys.data.length === 0 ? (
        <Empty title={t("keys.none")}>{makeable.length > 0 && t("keys.noneText")}</Empty>
      ) : (
        <DataTable
          caption={t("keys.title")}
          rows={keys.data}
          rowKey={(k) => k.id}
          columns={[
            {
              key: "name",
              title: t("keys.name"),
              cell: (k) => <span className="font-medium">{k.name}</span>,
            },
            {
              key: "key",
              title: t("keys.key"),
              cell: (k) => (
                <code className="font-mono text-xs" dir="ltr">
                  {`${k.key_prefix}…${k.last_four}`}
                </code>
              ),
              secondary: true,
            },
            { key: "project", title: t("keys.project"), cell: (k) => projectName(k.project_id) },
            { key: "owner", title: t("keys.owner"), cell: owner },
            {
              key: "ends",
              title: t("keys.ends"),
              cell: (k) => (
                <span className="flex flex-wrap items-center gap-2">
                  {day(k.expires_at)}
                  <Badge tone={tones[stateOf(k)]}>{t(`keys.state.${stateOf(k)}`)}</Badge>
                </span>
              ),
            },
            {
              key: "used",
              title: t("keys.lastUsed"),
              cell: (k) => (k.last_used_at ? moment(k.last_used_at) : t("keys.notUsed")),
            },
          ]}
          actions={(k) => {
            const state = stateOf(k);
            const inUse = state === "active";
            const works = (inUse || state === "replaced") && mayChange(org, me.user.id, k);
            return (
              works && (
                <div className="flex flex-wrap justify-end gap-2">
                  {inUse && <Button onClick={() => setRotating(k)}>{t("keys.rotate")}</Button>}
                  <Button onClick={() => setRevoking(k)}>{t("keys.revoke")}</Button>
                </div>
              )
            );
          }}
        />
      )}
      {making && (
        <NewKey
          me={me.user.id}
          org={org}
          projects={makeable}
          confirmed={confirmed}
          onClose={() => setMaking(false)}
          onMade={(m) => {
            setMaking(false);
            setMade(m);
          }}
        />
      )}
      {rotating && (
        <RotateKey
          org={org}
          apiKey={rotating}
          confirmed={confirmed}
          onClose={() => setRotating(null)}
          onMade={(m) => {
            setRotating(null);
            setMade(m);
          }}
        />
      )}
      <Dialog
        open={revoking !== null}
        onOpenChange={(o) => {
          if (!o) setRevoking(null);
        }}
        title={t("keys.revokeTitle", { name: revoking?.name ?? "" })}
        description={t("keys.revokeText")}
      >
        <FormMessage error={revoke.error} />
        <div className="flex flex-wrap justify-end gap-2">
          <Button onClick={() => setRevoking(null)}>{t("common.cancel")}</Button>
          <Button
            variant="main"
            disabled={revoke.isPending}
            onClick={() => revoking && revoke.mutate(revoking)}
          >
            {t("keys.revoke")}
          </Button>
        </div>
      </Dialog>
      {made && <ShownOnce made={made} onClose={() => setMade(null)} />}
      {confirmDialog}
    </div>
  );
}

type Confirmed = <T>(change: () => Promise<T>) => Promise<T>;

function NewKey({
  me,
  org,
  projects,
  confirmed,
  onClose,
  onMade,
}: {
  me: string;
  org: Organization;
  projects: { id: string; name: string }[];
  confirmed: Confirmed;
  onClose: () => void;
  onMade: (m: Made) => void;
}) {
  const { t } = useTranslation();
  const teams = useTeams(org.id).data ?? [];
  const [project, setProject] = useState(projects[0]?.id ?? "");
  const [team, setTeam] = useState("");
  const [name, setName] = useState("");
  const [ends, setEnds] = useState(localDay(new Date(), START_DAYS));
  const [addresses, setAddresses] = useState("");
  const [only, setOnly] = useState<string[]>([]);
  const [tried, setTried] = useState(false);
  const active = teams.filter((x) => x.project_id === project && x.status === "active");
  // Someone who manages only their own keys may name only a team they are in; the server checks it too.
  const onlyMine = !holds(org, project, "keys.manage");
  const mine = useQuery({
    queryKey: ["org", org.id, "my-teams", project, active.map((x) => x.id)],
    enabled: onlyMine && active.length > 0,
    queryFn: async () => {
      const found = await Promise.all(
        active.map(async (x) =>
          (await teamMembersOf(org.id, x.id)).some((m) => m.user_id === me) ? x.id : null,
        ),
      );
      return found.filter((id): id is string => id !== null);
    },
  });
  const inProject = onlyMine ? active.filter((x) => mine.data?.includes(x.id)) : active;
  const teamsWaiting = onlyMine && active.length > 0 && !mine.isSuccess;
  const catalog = useCatalog().data ?? [];
  const projectModels = useQuery({
    queryKey: ["org", org.id, "project-models", project],
    enabled: project !== "",
    queryFn: () =>
      everyPage((cursor) =>
        call(
          api.GET("/organizations/{organization_id}/projects/{project_id}/models", {
            params: {
              path: { organization_id: org.id, project_id: project },
              query: { limit: 200, ...(cursor ? { cursor } : {}) },
            },
          }),
        ),
      ),
  });
  const models = (projectModels.data ?? [])
    .map((m) => ({ id: m.model_id, name: catalog.find((c) => c.id === m.model_id)?.name ?? m.model_id }))
    .sort((a, b) => a.name.localeCompare(b.name));
  const make = useMutation({
    mutationFn: () =>
      confirmed(() =>
        call(
          api.POST("/organizations/{organization_id}/api-keys", {
            params: { path: { organization_id: org.id } },
            body: {
              project_id: project,
              team_id: team || null,
              name: name.trim(),
              // The end of the chosen day, on the person's own clock.
              expires_at: new Date(`${ends}T23:59:59`).toISOString(),
              allowed_ips: addresses
                .split(/[\s,]+/)
                .map((a) => a.trim())
                .filter(Boolean),
              model_ids: only,
            },
          }),
        ),
      ),
    onSuccess: async (answer) => {
      await refreshOrg(org.id, "api-keys");
      onMade(answer as Made);
    },
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    setTried(true);
    if (name.trim() && project && ends) make.mutate();
  };
  return (
    <Dialog
      open
      onOpenChange={(o) => {
        if (!o) onClose();
      }}
      title={t("keys.new")}
      description={t("keys.newText")}
    >
      <form onSubmit={submit} noValidate className="grid gap-4">
        <Field label={t("keys.name")} error={tried && !name.trim() ? t("common.required") : undefined}>
          {(control) => (
            <Input {...control} maxLength={200} value={name} onChange={(e) => setName(e.target.value)} />
          )}
        </Field>
        <Field label={t("keys.project")}>
          {(control) => (
            <NativeSelect
              {...control}
              value={project}
              onChange={(e) => {
                setProject(e.target.value);
                setTeam("");
                setOnly([]);
              }}
            >
              {projects.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </NativeSelect>
          )}
        </Field>
        <Field label={t("keys.team")} hint={t("keys.teamHint")}>
          {(control) => (
            <NativeSelect
              {...control}
              value={team}
              disabled={teamsWaiting}
              onChange={(e) => setTeam(e.target.value)}
            >
              <option value="">{t("keys.noTeam")}</option>
              {inProject.map((x) => (
                <option key={x.id} value={x.id}>
                  {x.name}
                </option>
              ))}
            </NativeSelect>
          )}
        </Field>
        {mine.isError && <Failed error={mine.error} onRetry={() => void mine.refetch()} />}
        <Field
          label={t("keys.ends")}
          hint={t("keys.endsHint")}
          error={tried && !ends ? t("common.required") : undefined}
        >
          {(control) => (
            <Input
              {...control}
              type="date"
              min={localDay(new Date(), 1)}
              max={localDay(new Date(), LONGEST_DAYS)}
              value={ends}
              onChange={(e) => setEnds(e.target.value)}
            />
          )}
        </Field>
        {models.length > 0 && (
          <fieldset className="grid gap-2">
            <legend className="text-sm font-medium">{t("keys.models")}</legend>
            <p className="text-sm text-muted-foreground">{t("keys.modelsHint")}</p>
            {models.map((m) => (
              <label key={m.id} className="flex items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  className="size-4 accent-current"
                  checked={only.includes(m.id)}
                  onChange={(e) =>
                    setOnly(e.target.checked ? [...only, m.id] : only.filter((x) => x !== m.id))
                  }
                />
                {m.name}
              </label>
            ))}
          </fieldset>
        )}
        <Field label={t("keys.addresses")} hint={t("keys.addressesHint")}>
          {(control) => (
            <Input {...control} dir="ltr" value={addresses} onChange={(e) => setAddresses(e.target.value)} />
          )}
        </Field>
        <FormMessage error={make.error} />
        <Button type="submit" variant="main" disabled={make.isPending}>
          {t("keys.make")}
        </Button>
      </form>
    </Dialog>
  );
}

function RotateKey({
  org,
  apiKey,
  confirmed,
  onClose,
  onMade,
}: {
  org: Organization;
  apiKey: ApiKey;
  confirmed: Confirmed;
  onClose: () => void;
  onMade: (m: Made) => void;
}) {
  const { t } = useTranslation();
  const [hours, setHours] = useState(START_OVERLAP_HOURS);
  const rotate = useMutation({
    mutationFn: () =>
      confirmed(() =>
        call(
          api.POST("/organizations/{organization_id}/api-keys/{api_key_id}/rotate", {
            params: { path: { organization_id: org.id, api_key_id: apiKey.id } },
            body: { overlap_hours: hours },
          }),
        ),
      ),
    onSuccess: async (answer) => {
      await refreshOrg(org.id, "api-keys");
      onMade(answer as Made);
    },
  });
  const valid = Number.isInteger(hours) && hours >= 1 && hours <= 168;
  return (
    <Dialog
      open
      onOpenChange={(o) => {
        if (!o) onClose();
      }}
      title={t("keys.rotateTitle", { name: apiKey.name })}
      description={t("keys.rotateText")}
    >
      <form
        noValidate
        className="grid gap-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (valid) rotate.mutate();
        }}
      >
        <Field
          label={t("keys.overlap")}
          hint={t("keys.overlapHint")}
          error={valid ? undefined : t("keys.overlapHint")}
        >
          {(control) => (
            <Input
              {...control}
              type="number"
              min={1}
              max={168}
              value={hours}
              onChange={(e) => setHours(Number(e.target.value))}
            />
          )}
        </Field>
        <FormMessage error={rotate.error} />
        <Button type="submit" variant="main" disabled={rotate.isPending}>
          {t("keys.rotate")}
        </Button>
      </form>
    </Dialog>
  );
}

/** The new key, shown this once: only its fingerprint is kept. */
function ShownOnce({ made, onClose }: { made: Made; onClose: () => void }) {
  const { t } = useTranslation();
  const [copied, setCopied] = useState(false);
  return (
    <Dialog
      open
      onOpenChange={(o) => {
        if (!o) onClose();
      }}
      title={t("keys.madeTitle", { name: made.record.name })}
      description={t("keys.madeText")}
    >
      <code className="block rounded-lg bg-muted p-4 font-mono text-sm break-all" dir="ltr">
        {made.key}
      </code>
      <div className="flex flex-wrap gap-2">
        <Button
          onClick={() =>
            void navigator.clipboard.writeText(made.key).then(
              () => setCopied(true),
              () => setCopied(false),
            )
          }
        >
          {copied ? <Check aria-hidden /> : <Copy aria-hidden />}
          {copied ? t("keys.copied") : t("keys.copy")}
        </Button>
        <Button variant="main" onClick={onClose}>
          {t("keys.done")}
        </Button>
      </div>
    </Dialog>
  );
}
