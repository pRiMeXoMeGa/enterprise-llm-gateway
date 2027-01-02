import { useMutation, useQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import type { TFunction } from "i18next";
import { Check, Plus, X } from "lucide-react";
import { type FormEvent, useState } from "react";
import { useTranslation } from "react-i18next";
import { ApiFailure, api, call, callVersioned, type Schemas } from "@/api/client";
import {
  everyPage,
  type Me,
  type Organization,
  refreshOrg,
  useMemberNames,
  useProjects,
} from "@/api/queries";
import { useConfirmed } from "@/components/confirm";
import { type Column, DataTable } from "@/components/data-table";
import { Badge, PageHeader, Row, SidePanel } from "@/components/page";
import { Empty, Failed, FormMessage, Loading, NoData } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import {
  inForce,
  latestPerAbility,
  type ModelState,
  modelState,
  NO_PRICE,
  priceLines,
  priceText,
  type TypedPrice,
} from "@/lib/model-state";
import { choosesFormat, formatsFor, guessSpeaks, type Speaks } from "@/pages/formats";
import { type Account, useAccounts } from "@/pages/models";

type Deployment = Schemas["Deployment"];
type CatalogModel = Schemas["Model"];
type AbilityTest = Schemas["AbilityTest"];
type Price = Schemas["Price"];
type PricePage = { items: Price[]; next_cursor: string | null };
type Found = {
  name: string;
  state: "new" | "not_allowed" | "not_yet" | "ready" | "in_use" | "missing";
  model_id: string | null;
  kind: string | null;
  deployment_id: string | null;
};

const inOrg = (org: string) => ({ organization_id: org });
const page = (cursor: string | undefined) => ({ limit: 200, ...(cursor ? { cursor } : {}) });
const ABILITIES = [
  "chat",
  "streaming",
  "tools",
  "images",
  "documents",
  "structured_output",
  "reasoning_levels",
  "audio",
] as const;
const CHOSEN_STATES = ["preview", "enabled", "disabled"] as const;
const TONE: Record<ModelState, "good" | "stop" | "quiet"> = {
  on: "good",
  preview: "good",
  notAllowed: "stop",
  retired: "stop",
  blocked: "quiet",
  needsPrice: "quiet",
  notInUse: "quiet",
};

function useDeployments(org: string) {
  return useQuery({
    queryKey: ["org", org, "deployments"],
    queryFn: () =>
      everyPage((cursor) =>
        call(
          api.GET("/organizations/{organization_id}/deployments", {
            params: { path: inOrg(org), query: page(cursor) },
          }),
        ),
      ),
  });
}

export function useCatalog() {
  return useQuery({
    queryKey: ["catalog"],
    queryFn: () => everyPage((cursor) => call(api.GET("/models", { params: { query: page(cursor) } }))),
  });
}

const seconds = (ms: number) => (ms / 1000).toFixed(1);

// The Models and routes tab ------------------------------------------------------------------------------------------

export function ModelsInRegion({ org }: { org: Organization }) {
  const { t } = useTranslation();
  const deployments = useDeployments(org.id);
  const catalog = useCatalog();
  const accounts = useAccounts(org.id, org.permissions.includes("providers.read"));
  if (deployments.isPending || catalog.isPending) return <Loading />;
  const failed = deployments.error ?? catalog.error ?? accounts.error;
  if (failed) return <Failed error={failed} onRetry={() => void deployments.refetch()} />;
  const models = new Map(catalog.data?.map((m) => [m.id, m]));
  const accountOf = new Map(accounts.data?.map((a) => [a.id, a]));
  const rows = deployments.data ?? [];
  const stateOf = (d: Deployment) => modelState(d, accountOf.get(d.account_id)?.allowed_here ?? true);
  const columns: Column<Deployment>[] = [
    {
      key: "model",
      title: t("models.catalog.columns.model"),
      cell: (d) => (
        <span className="grid">
          <Link
            to="/organizations/$org/models/$deployment"
            params={{ org: org.id, deployment: d.id }}
            className="font-medium underline underline-offset-4"
          >
            {d.provider_model_name}
          </Link>
          <span className="text-muted-foreground">
            {accountOf.get(d.account_id)?.name ?? models.get(d.model_id)?.made_by}
          </span>
        </span>
      ),
    },
    {
      key: "last24",
      title: t("models.catalog.columns.last24"),
      cell: (d) => (stateOf(d) === "notAllowed" ? t("models.catalog.outsideRegion") : <NoData />),
    },
    { key: "worked", title: t("models.catalog.columns.worked"), cell: () => <NoData /> },
    { key: "slowest", title: t("models.catalog.columns.slowest"), cell: () => <NoData /> },
    { key: "cost", title: t("models.catalog.columns.costToday"), cell: () => <NoData /> },
    {
      key: "state",
      title: t("models.catalog.columns.state"),
      cell: (d) => <Badge tone={TONE[stateOf(d)]}>{t(`models.catalog.states.${stateOf(d)}`)}</Badge>,
    },
  ];
  return (
    <div className="grid gap-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-lg font-semibold">{t("models.catalog.inRegion")}</h2>
        {mayAddModels(org) && <AddModelButton org={org} />}
      </div>
      {rows.length === 0 ? (
        <Empty title={t("models.catalog.noModels")}>
          {org.permissions.includes("models.manage") && t("models.catalog.noModelsText")}
        </Empty>
      ) : (
        <DataTable
          rows={rows}
          columns={columns}
          rowKey={(d) => d.id}
          caption={t("models.catalog.inRegion")}
        />
      )}
      <p className="text-sm text-muted-foreground">{t("models.catalog.routesLater")}</p>
    </div>
  );
}

/** Adding a model asks the provider accounts which models they offer, so it needs both rights. */
export const mayAddModels = (org: Organization) =>
  org.permissions.includes("models.manage") && org.permissions.includes("providers.manage");

function AddModelButton({ org }: { org: Organization }) {
  const { t } = useTranslation();
  return (
    <Link
      to="/organizations/$org/models/add"
      params={{ org: org.id }}
      className="inline-flex h-9 items-center gap-2 rounded-md bg-primary px-4 text-sm font-medium text-primary-foreground"
    >
      <Plus aria-hidden />
      {t("models.catalog.addModel")}
    </Link>
  );
}

// One model ------------------------------------------------------------------------------------------------------------

function useDeployment(org: string, id: string) {
  return useQuery({
    queryKey: ["org", org, "deployments", id],
    queryFn: () =>
      callVersioned(
        api.GET("/organizations/{organization_id}/deployments/{deployment_id}", {
          params: { path: { organization_id: org, deployment_id: id } },
        }),
      ),
  });
}

function useAbilityTests(org: string, id: string) {
  return useQuery({
    queryKey: ["org", org, "deployments", id, "tests"],
    queryFn: () =>
      everyPage((cursor) =>
        call(
          api.GET("/organizations/{organization_id}/deployments/{deployment_id}/ability-tests", {
            params: { path: { organization_id: org, deployment_id: id }, query: page(cursor) },
          }),
        ),
      ),
  });
}

function usePrices(org: Organization, model: string | undefined) {
  return useQuery({
    queryKey: ["org", org.id, "prices", model],
    enabled: Boolean(model) && org.permissions.includes("prices.read"),
    queryFn: () =>
      everyPage(
        (cursor) =>
          // The list can also come as a CSV file; asked for plainly it is JSON.
          call(
            api.GET("/organizations/{organization_id}/prices", {
              params: { path: inOrg(org.id), query: { ...page(cursor), model_id: model ?? "" } },
            }),
          ) as Promise<PricePage>,
      ),
  });
}

function detailOf(test: AbilityTest, t: TFunction): string {
  const details: Record<string, unknown> = test.details;
  const firstWords = details.first_words_ms;
  const dimensions = details.dimensions;
  if (details.planned) return t("models.catalog.planned");
  if (typeof firstWords === "number") return t("models.catalog.firstWords", { seconds: seconds(firstWords) });
  if (typeof dimensions === "number") return t("models.catalog.dimensions", { count: dimensions });
  if (typeof test.measured_ms === "number" && test.result === "works")
    return t("models.catalog.tookMs", { seconds: seconds(test.measured_ms) });
  return "";
}

export function Abilities({ tests }: { tests: AbilityTest[] }) {
  const { t } = useTranslation();
  const latest = latestPerAbility(tests);
  const shown = latest.has("embeddings") ? (["embeddings"] as const) : ABILITIES;
  const rows = shown.map((a) => ({ ability: a, test: latest.get(a) }));
  const columns: Column<(typeof rows)[number]>[] = [
    {
      key: "ability",
      title: t("models.catalog.ability"),
      cell: (r) => t(`models.catalog.abilities.${r.ability}`),
    },
    {
      key: "result",
      title: t("models.catalog.result"),
      cell: (r) =>
        r.test ? (
          <Badge tone={r.test.result === "works" ? "good" : r.test.result === "failed" ? "stop" : "quiet"}>
            {t(`models.catalog.results.${r.test.result}`)}
          </Badge>
        ) : (
          <NoData />
        ),
    },
    { key: "detail", title: t("models.catalog.detail"), cell: (r) => (r.test ? detailOf(r.test, t) : "") },
  ];
  return (
    <DataTable rows={rows} columns={columns} rowKey={(r) => r.ability} caption={t("models.catalog.canDo")} />
  );
}

export function ModelDetailPage({
  me,
  org,
  deploymentId,
}: {
  me: NonNullable<Me>;
  org: Organization;
  deploymentId: string;
}) {
  const { t, i18n } = useTranslation();
  const deployment = useDeployment(org.id, deploymentId);
  const tests = useAbilityTests(org.id, deploymentId);
  const catalog = useCatalog();
  const accounts = useAccounts(org.id, org.permissions.includes("providers.read"));
  const manages = org.permissions.includes("models.manage");
  const retest = useMutation({
    mutationFn: () =>
      call(
        api.POST("/organizations/{organization_id}/deployments/{deployment_id}/ability-tests", {
          params: { path: { organization_id: org.id, deployment_id: deploymentId } },
        }),
      ),
    onSuccess: () => refreshOrg(org.id, "deployments"),
  });
  if (deployment.isPending || tests.isPending) return <Loading />;
  if (deployment.isError)
    return <Failed error={deployment.error} onRetry={() => void deployment.refetch()} />;
  const d = deployment.data.data;
  const model = catalog.data?.find((m) => m.id === d.model_id);
  const account = accounts.data?.find((a) => a.id === d.account_id);
  const found = tests.data ?? [];
  const last = found
    .map((x) => x.tested_at)
    .sort()
    .at(-1);
  const retired = d.status === "retired";
  return (
    <div className="grid gap-6">
      <PageHeader
        title={d.provider_model_name}
        text={account?.name}
        actions={
          <Link
            to="/organizations/$org/$page"
            params={{ org: org.id, page: "models" }}
            className="inline-flex h-9 items-center rounded-md border px-4 text-sm font-medium"
          >
            {t("models.catalog.allModels")}
          </Link>
        }
      />
      <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,22rem)]">
        <div className="grid gap-6">
          <section className="grid gap-4 rounded-lg border p-5" aria-labelledby="can-do">
            <div className="flex flex-wrap items-start justify-between gap-4">
              <div className="grid gap-1">
                <h2 id="can-do" className="text-lg font-semibold">
                  {t("models.catalog.canDo")}
                </h2>
                <p className="text-sm text-muted-foreground">
                  {last
                    ? t("models.catalog.testedAt", {
                        when: new Date(last).toLocaleString(i18n.language, {
                          dateStyle: "medium",
                          timeStyle: "short",
                        }),
                      })
                    : t("models.catalog.notTested")}
                </p>
              </div>
              {manages && !retired && (
                <Button onClick={() => retest.mutate()} disabled={retest.isPending}>
                  {t("models.catalog.testAgain")}
                </Button>
              )}
            </div>
            <FormMessage error={retest.error} />
            <Abilities tests={found} />
          </section>
          <WhoUsesIt org={org} modelId={d.model_id} />
        </div>
        <div className="grid gap-6">
          <StatePanel org={org} deployment={d} etag={deployment.data.etag} />
          <Limits me={me} org={org} deployment={d} model={model} />
        </div>
      </div>
    </div>
  );
}

function StatePanel({ org, deployment, etag }: { org: Organization; deployment: Deployment; etag: string }) {
  const { t } = useTranslation();
  const [chosen, setChosen] = useState<string>(deployment.status);
  const manages = org.permissions.includes("models.manage");
  const retired = deployment.status === "retired";
  const save = useMutation({
    mutationFn: () =>
      call(
        api.PATCH("/organizations/{organization_id}/deployments/{deployment_id}", {
          params: {
            path: { organization_id: org.id, deployment_id: deployment.id },
            header: { "If-Match": etag },
          },
          body: { status: chosen as "preview" },
        }),
      ),
    onSuccess: () => refreshOrg(org.id, "deployments"),
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    save.mutate();
  };
  return (
    <SidePanel title={t("models.catalog.state")}>
      {retired ? (
        <p className="text-sm">{t("models.catalog.retiredText")}</p>
      ) : (
        <form onSubmit={submit} className="grid gap-3">
          <fieldset className="grid gap-2" disabled={!manages}>
            <legend className="sr-only">{t("models.catalog.state")}</legend>
            {CHOSEN_STATES.map((s) => (
              <label
                key={s}
                className="flex cursor-pointer items-start gap-3 rounded-md border p-3 text-sm has-checked:border-foreground"
              >
                <input
                  type="radio"
                  name="state"
                  className="mt-0.5 size-4 accent-current"
                  checked={chosen === s}
                  onChange={() => setChosen(s)}
                />
                <span className="grid">
                  <span className="font-medium">{t(`models.catalog.stateChoices.${s}.name`)}</span>
                  <span className="text-muted-foreground">{t(`models.catalog.stateChoices.${s}.text`)}</span>
                </span>
              </label>
            ))}
          </fieldset>
          <FormMessage error={save.error} />
          {manages && (
            <div>
              <Button type="submit" variant="main" disabled={save.isPending || chosen === deployment.status}>
                {t("common.save")}
              </Button>
            </div>
          )}
        </form>
      )}
    </SidePanel>
  );
}

function Limits({
  me,
  org,
  deployment,
  model,
}: {
  me: NonNullable<Me>;
  org: Organization;
  deployment: Deployment;
  model: CatalogModel | undefined;
}) {
  const { t, i18n } = useTranslation();
  const prices = usePrices(org, deployment.model_id);
  const names = useMemberNames(org).data ?? [];
  const [confirmed, confirmDialog] = useConfirmed();
  const approve = useMutation({
    mutationFn: (id: string) =>
      confirmed(() =>
        call(
          api.POST("/organizations/{organization_id}/prices/{price_id}/approve", {
            params: { path: { organization_id: org.id, price_id: id } },
          }),
        ),
      ),
    onSuccess: async () => {
      await refreshOrg(org.id, "prices");
      await refreshOrg(org.id, "deployments");
    },
  });
  const caps = model?.capabilities;
  const count = (n: number | null | undefined) =>
    n ? t("models.catalog.tokens", { amount: n.toLocaleString(i18n.language) }) : <NoData />;
  const now = new Date().toISOString();
  const all = prices.data ?? [];
  const current = inForce(all, now);
  const waiting = all.filter((p) => p.status === "proposed");
  const shownPrice = (p: Price) => {
    const text = priceText(p.lines);
    return text.output
      ? t("models.catalog.priceInOut", { input: text.input, output: text.output })
      : t("models.catalog.priceIn", { input: text.input });
  };
  const mayApprove = org.permissions.includes("prices.manage");
  return (
    <SidePanel title={t("models.catalog.limits")}>
      <div className="grid gap-3">
        <Row title={t("models.catalog.longestInput")}>
          <span>{count(caps?.context_tokens)}</span>
        </Row>
        <Row title={t("models.catalog.longestAnswer")}>
          <span>{count(caps?.max_output_tokens)}</span>
        </Row>
        <Row title={t("models.catalog.price")}>
          <span>{current ? shownPrice(current) : t("models.catalog.noPrice")}</span>
        </Row>
        <Row title={t("models.catalog.lastDay")}>
          <span>
            {model?.retires_on
              ? new Date(model.retires_on).toLocaleDateString(i18n.language)
              : t("models.catalog.noLastDay")}
          </span>
        </Row>
      </div>
      {waiting.map((p) => (
        <div key={p.id} className="grid gap-2 rounded-md bg-muted p-3 text-sm">
          <span className="font-medium">{t("models.catalog.waitingPrice")}</span>
          <span>
            {shownPrice(p)} · {names.find((n) => n.user_id === p.proposed_by)?.display_name ?? ""}
          </span>
          {mayApprove &&
            (p.proposed_by === me.user.id ? (
              <span className="text-muted-foreground">{t("models.catalog.ownProposal")}</span>
            ) : (
              <div>
                <Button variant="main" onClick={() => approve.mutate(p.id)} disabled={approve.isPending}>
                  {t("models.catalog.approve")}
                </Button>
              </div>
            ))}
        </div>
      ))}
      <FormMessage error={approve.error} />
      {mayApprove && !current && waiting.length === 0 && (
        <ProposePrice org={org} modelId={deployment.model_id} />
      )}
      {confirmDialog}
    </SidePanel>
  );
}

const BASES = ["contract_price", "internal_rate"] as const;

function ProposePrice({ org, modelId }: { org: Organization; modelId: string }) {
  const { t } = useTranslation();
  const [price, setPrice] = useState<TypedPrice>(NO_PRICE);
  const [basis, setBasis] = useState<(typeof BASES)[number]>("contract_price");
  const [source, setSource] = useState("");
  const [tried, setTried] = useState(false);
  const propose = useMutation({
    mutationFn: () =>
      call(
        api.POST("/organizations/{organization_id}/prices", {
          params: { path: inOrg(org.id) },
          body: { model_id: modelId, source: source.trim(), basis, lines: priceLines(price) },
        }),
      ),
    onSuccess: () => refreshOrg(org.id, "prices"),
  });
  const noInput = !price.input.trim();
  const submit = (e: FormEvent) => {
    e.preventDefault();
    setTried(true);
    if (!noInput && source.trim()) propose.mutate();
  };
  return (
    <form onSubmit={submit} className="grid gap-3 border-t pt-4" noValidate>
      <h3 className="font-medium">{t("models.catalog.proposeTitle")}</h3>
      <PriceFields value={price} onChange={setPrice} hint={t("models.catalog.priceHint")} />
      {tried && noInput && <p className="text-sm text-destructive">{t("models.catalog.priceNeeded")}</p>}
      <fieldset className="grid gap-2">
        <legend className="mb-1 text-sm font-medium">{t("models.catalog.basis")}</legend>
        {BASES.map((b) => (
          <label key={b} className="flex items-center gap-2 text-sm">
            <input
              type="radio"
              name="basis"
              className="size-4 accent-current"
              checked={basis === b}
              onChange={() => setBasis(b)}
            />
            {t(`models.catalog.bases.${b}`)}
          </label>
        ))}
      </fieldset>
      <Field
        label={t("models.catalog.priceSource")}
        hint={t("models.catalog.priceSourceHint")}
        error={tried && !source.trim() ? t("common.required") : undefined}
      >
        {(control) => (
          <Input {...control} maxLength={200} value={source} onChange={(e) => setSource(e.target.value)} />
        )}
      </Field>
      <FormMessage error={propose.error} />
      <div>
        <Button type="submit" disabled={propose.isPending}>
          {t("models.catalog.propose")}
        </Button>
      </div>
    </form>
  );
}

function useProjectModels(org: string, projects: string[]) {
  return useQuery({
    queryKey: ["org", org, "project-models", projects],
    queryFn: async () => {
      const found = await Promise.all(
        projects.map(async (id) => ({
          id,
          models: await everyPage((cursor) =>
            call(
              api.GET("/organizations/{organization_id}/projects/{project_id}/models", {
                params: { path: { organization_id: org, project_id: id }, query: page(cursor) },
              }),
            ),
          ),
        })),
      );
      return found;
    },
  });
}

function WhoUsesIt({ org, modelId }: { org: Organization; modelId: string }) {
  const { t } = useTranslation();
  const projects = useProjects(org.id);
  const list = (projects.data ?? []).filter((p) => p.status !== "archived");
  const allowed = useProjectModels(
    org.id,
    list.map((p) => p.id),
  );
  const [adding, setAdding] = useState("");
  const manages = org.permissions.includes("models.manage");
  const allow = useMutation({
    mutationFn: (project: string) =>
      call(
        api.POST("/organizations/{organization_id}/projects/{project_id}/models", {
          params: { path: { organization_id: org.id, project_id: project } },
          body: { model_id: modelId },
        }),
      ),
    onSuccess: async () => {
      setAdding("");
      await refreshOrg(org.id, "project-models");
    },
  });
  const remove = useMutation({
    mutationFn: (project: string) =>
      call(
        api.DELETE("/organizations/{organization_id}/projects/{project_id}/models/{model_id}", {
          params: { path: { organization_id: org.id, project_id: project, model_id: modelId } },
        }),
      ),
    onSuccess: () => refreshOrg(org.id, "project-models"),
  });
  const using = new Set(
    (allowed.data ?? []).filter((p) => p.models.some((m) => m.model_id === modelId)).map((p) => p.id),
  );
  const rows = list.filter((p) => using.has(p.id));
  const others = list.filter((p) => !using.has(p.id));
  const columns: Column<(typeof rows)[number]>[] = [
    { key: "project", title: t("models.catalog.project"), cell: (p) => p.name },
    { key: "through", title: t("models.catalog.through"), cell: () => <NoData /> },
    { key: "requests", title: t("models.catalog.requests"), cell: () => <NoData /> },
    { key: "cost", title: t("models.catalog.costMonth"), cell: () => <NoData /> },
  ];
  return (
    <section className="grid gap-4 rounded-lg border p-5" aria-labelledby="who-uses">
      <h2 id="who-uses" className="text-lg font-semibold">
        {t("models.catalog.whoUses")}
      </h2>
      {allowed.isPending || projects.isPending ? (
        <Loading />
      ) : rows.length === 0 ? (
        <p className="text-sm text-muted-foreground">{t("models.catalog.noProjects")}</p>
      ) : (
        <DataTable
          rows={rows}
          columns={columns}
          rowKey={(p) => p.id}
          caption={t("models.catalog.whoUses")}
          actions={
            manages
              ? (p) => (
                  <Button onClick={() => remove.mutate(p.id)} disabled={remove.isPending}>
                    {t("models.catalog.remove")}
                  </Button>
                )
              : undefined
          }
        />
      )}
      {manages && others.length > 0 && (
        <form
          className="flex flex-wrap items-end gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            if (adding) allow.mutate(adding);
          }}
        >
          <Field label={t("models.catalog.allowProject")}>
            {(control) => (
              <select
                {...control}
                className="h-9 rounded-md border bg-background px-3 text-sm"
                value={adding}
                onChange={(e) => setAdding(e.target.value)}
              >
                <option value="" />
                {others.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </select>
            )}
          </Field>
          <Button type="submit" disabled={!adding || allow.isPending}>
            {t("models.catalog.allow")}
          </Button>
        </form>
      )}
      <FormMessage error={allow.error ?? remove.error} />
    </section>
  );
}

// Add a model ----------------------------------------------------------------------------------------------------------

export function AddModelPage({ me, org }: { me: NonNullable<Me>; org: Organization }) {
  const { t } = useTranslation();
  const accounts = useAccounts(org.id);
  const usable = (accounts.data ?? []).filter((a) => a.status === "active" && a.allowed_here);
  const [accountId, setAccountId] = useState<string>("");
  const account = usable.find((a) => a.id === (accountId || usable[0]?.id));
  const [chosen, setChosen] = useState<string | null>(null);
  const found = useQuery({
    queryKey: ["org", org.id, "discover", account?.id],
    enabled: Boolean(account),
    queryFn: () =>
      call(
        api.POST("/organizations/{organization_id}/accounts/{account_id}/discover", {
          params: { path: { organization_id: org.id, account_id: account?.id ?? "" } },
        }),
      ),
  });
  if (accounts.isPending) return <Loading />;
  if (accounts.isError) return <Failed error={accounts.error} onRetry={() => void accounts.refetch()} />;
  const items = (found.data?.items ?? []) as Found[];
  const selected = items.find((x) => x.name === chosen);
  return (
    <div className="grid gap-6">
      <PageHeader title={t("models.catalog.addTitle")} text={t("models.catalog.addText")} />
      {usable.length === 0 ? (
        <Empty title={t("models.catalog.noAccounts")} />
      ) : (
        <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,22rem)_minmax(0,1fr)]">
          <section className="grid gap-3 rounded-lg border p-4" aria-label={t("models.catalog.account")}>
            <Field label={t("models.catalog.account")}>
              {(control) => (
                <select
                  {...control}
                  className="h-9 rounded-md border bg-background px-3 text-sm"
                  value={account?.id ?? ""}
                  onChange={(e) => {
                    setAccountId(e.target.value);
                    setChosen(null);
                  }}
                >
                  {usable.map((a) => (
                    <option key={a.id} value={a.id}>
                      {a.name}
                    </option>
                  ))}
                </select>
              )}
            </Field>
            {found.isPending ? (
              <p className="text-sm text-muted-foreground">{t("models.catalog.looking")}</p>
            ) : found.isError ? (
              <Failed error={found.error} onRetry={() => void found.refetch()} />
            ) : (
              <fieldset className="grid gap-2">
                <legend className="sr-only">{t("models.catalog.columns.model")}</legend>
                {items.map((x) => (
                  <label
                    key={x.name}
                    className="flex cursor-pointer items-center justify-between gap-3 rounded-md border p-3 text-sm has-checked:border-foreground"
                  >
                    <span className="flex items-center gap-3">
                      <input
                        type="radio"
                        name="found"
                        className="size-4 accent-current"
                        checked={chosen === x.name}
                        onChange={() => setChosen(x.name)}
                      />
                      <span className="grid">
                        <span className="font-medium">{x.name}</span>
                        {x.kind && (
                          <span className="text-muted-foreground">
                            {t(`models.catalog.kinds.${x.kind as "chat"}`, { defaultValue: x.kind })}
                          </span>
                        )}
                      </span>
                    </span>
                    <Badge tone={x.state === "ready" || x.state === "in_use" ? "good" : "quiet"}>
                      {t(`models.catalog.found.${x.state}`)}
                    </Badge>
                  </label>
                ))}
                <p className="text-sm text-muted-foreground">
                  {t("models.catalog.foundCount", { count: items.length })}
                </p>
              </fieldset>
            )}
          </section>
          {selected && account && (
            <ChosenModel
              key={`${account.id}-${selected.name}`}
              me={me}
              org={org}
              account={account}
              found={selected}
            />
          )}
        </div>
      )}
    </div>
  );
}

function ChosenModel({
  me,
  org,
  account,
  found,
}: {
  me: NonNullable<Me>;
  org: Organization;
  account: Account;
  found: Found;
}) {
  const { t } = useTranslation();
  if (found.state === "ready") return <Connect org={org} account={account} found={found} />;
  const text =
    found.state === "new"
      ? "models.catalog.newText"
      : found.state === "not_allowed"
        ? "models.catalog.notAllowedText"
        : found.state === "not_yet"
          ? "models.catalog.notYetText"
          : found.state === "missing"
            ? "models.catalog.missingText"
            : "models.catalog.inUseText";
  const forOwner = me.platform_owner && (found.state === "new" || found.state === "not_allowed");
  return (
    <SidePanel title={found.name}>
      <p className="text-sm">{t(text)}</p>
      {forOwner && (
        <Link
          to="/region/$page"
          params={{ page: "regionModels" }}
          className="text-sm underline underline-offset-4"
        >
          {t("models.catalog.openRegionModels")}
        </Link>
      )}
      {found.deployment_id && (
        <Link
          to="/organizations/$org/models/$deployment"
          params={{ org: org.id, deployment: found.deployment_id }}
          className="text-sm underline underline-offset-4"
        >
          {found.name}
        </Link>
      )}
    </SidePanel>
  );
}

export function PriceFields({
  value,
  onChange,
  hint,
}: {
  value: TypedPrice;
  onChange: (price: TypedPrice) => void;
  hint: string;
}) {
  const { t } = useTranslation();
  const labels = {
    input: t("models.catalog.priceInput"),
    cached: t("models.catalog.priceCached"),
    output: t("models.catalog.priceOutput"),
  };
  return (
    <fieldset className="grid gap-2">
      <legend className="mb-1 text-sm font-medium">{t("models.catalog.priceTitle")}</legend>
      <div className="grid gap-3 sm:grid-cols-3">
        {(["input", "cached", "output"] as const).map((k) => (
          <Field key={k} label={labels[k]}>
            {(control) => (
              <Input
                {...control}
                inputMode="decimal"
                autoComplete="off"
                maxLength={21}
                value={value[k]}
                onChange={(e) => onChange({ ...value, [k]: e.target.value })}
              />
            )}
          </Field>
        ))}
      </div>
      <p className="text-sm text-muted-foreground">{hint}</p>
    </fieldset>
  );
}

function Connect({ org, account, found }: { org: Organization; account: Account; found: Found }) {
  const { t, i18n } = useTranslation();
  const navigate = useNavigate();
  const catalog = useCatalog();
  const projects = (useProjects(org.id).data ?? []).filter((p) => p.status !== "archived");
  const model = catalog.data?.find((m) => m.id === found.model_id);
  const places = useQuery({
    queryKey: ["org", org.id, "locations"],
    queryFn: () =>
      call(api.GET("/organizations/{organization_id}/locations", { params: { path: inOrg(org.id) } })),
  });
  const prices = usePrices(org, found.model_id ?? undefined);
  const [place, setPlace] = useState("");
  const [speaks, setSpeaks] = useState<Speaks>(guessSpeaks(found.name));
  const [untested, setUntested] = useState(false);
  const [made, setMade] = useState<Deployment | null>(null);
  const [tests, setTests] = useState<AbilityTest[]>([]);
  const [took, setTook] = useState(0);
  const [price, setPrice] = useState<TypedPrice>(NO_PRICE);
  const [who, setWho] = useState<"preview" | "enabled">("preview");
  const preview = who === "preview";
  const [picked, setPicked] = useState<string[]>([]);
  const [waiting, setWaiting] = useState(false);
  const setsPrices = org.permissions.includes("prices.manage");
  const chosenPlace = place || places.data?.items[0]?.code || "";
  const now = new Date().toISOString();
  const approved = inForce(prices.data ?? [], now);
  const tryIt = useMutation({
    mutationFn: async () => {
      const started = Date.now();
      const deployment =
        made ??
        (await call(
          api.POST("/organizations/{organization_id}/deployments", {
            params: { path: inOrg(org.id) },
            body: {
              account_id: account.id,
              model_id: found.model_id ?? "",
              provider_model_name: found.name,
              accepts_formats: formatsFor(
                account.connection_type,
                found.kind,
                speaks,
              ) as Deployment["accepts_formats"],
              processing_location: chosenPlace,
            },
          }),
        ));
      setMade(deployment);
      try {
        const result = await call(
          api.POST("/organizations/{organization_id}/deployments/{deployment_id}/ability-tests", {
            params: { path: { organization_id: org.id, deployment_id: deployment.id } },
          }),
        );
        setTests(result.items);
      } catch (e) {
        if (!(e instanceof ApiFailure && e.code === "not_ready_yet")) throw e;
        setUntested(true); // saved; its abilities come from the catalog until such tests come
      }
      setTook(Date.now() - started);
      await refreshOrg(org.id, "deployments");
    },
  });
  const finish = useMutation({
    mutationFn: async () => {
      if (!made) return;
      const lines = priceLines(price);
      if (setsPrices && !approved && lines.length > 0)
        await call(
          api.POST("/organizations/{organization_id}/prices", {
            params: { path: inOrg(org.id) },
            body: {
              model_id: made.model_id,
              source: account.name,
              basis: account.is_self_hosted ? "internal_rate" : "contract_price",
              lines,
            },
          }),
        );
      if (who === "preview")
        for (const project of picked)
          await call(
            api.POST("/organizations/{organization_id}/projects/{project_id}/models", {
              params: { path: { organization_id: org.id, project_id: project } },
              body: { model_id: made.model_id },
            }),
          );
      if (approved) {
        const current = await callVersioned(
          api.GET("/organizations/{organization_id}/deployments/{deployment_id}", {
            params: { path: { organization_id: org.id, deployment_id: made.id } },
          }),
        );
        await call(
          api.PATCH("/organizations/{organization_id}/deployments/{deployment_id}", {
            params: {
              path: { organization_id: org.id, deployment_id: made.id },
              header: { "If-Match": current.etag },
            },
            body: { status: who },
          }),
        );
        await refreshOrg(org.id, "deployments");
        await navigate({
          to: "/organizations/$org/models/$deployment",
          params: { org: org.id, deployment: made.id },
        });
      } else {
        await refreshOrg(org.id, "deployments");
        await refreshOrg(org.id, "prices");
        setWaiting(true);
      }
    },
  });
  const latest = latestPerAbility(tests);
  const result = (a: string) => latest.get(a)?.result;
  const checks: { key: string; label: string; ok: boolean | undefined; text: string }[] = made
    ? [
        {
          key: "place",
          label: t("models.catalog.place"),
          ok: true,
          text:
            places.data?.items.find((p) => p.code === made.processing_location)?.description ??
            made.processing_location,
        },
        ...(untested
          ? [
              {
                key: "abilities",
                label: t("models.catalog.abilities.chat"),
                ok: undefined,
                text: t("models.catalog.notTestedYet"),
              },
            ]
          : found.kind === "embedding"
            ? [
                {
                  key: "embeddings",
                  label: t("models.catalog.abilities.embeddings"),
                  ok: result("embeddings") === "works",
                  text: t(`models.catalog.results.${result("embeddings") ?? "failed"}`),
                },
              ]
            : (["chat", "tools", "images"] as const).map((a) => ({
                key: a,
                label: t(`models.catalog.abilities.${a}`),
                ok: result(a) === "works",
                text: t(`models.catalog.results.${result(a) ?? "failed"}`),
              }))),
        {
          key: "longest",
          label: t("models.catalog.longestInput"),
          ok: Boolean(model?.capabilities?.context_tokens),
          text: model?.capabilities?.context_tokens
            ? t("models.catalog.tokens", {
                amount: model.capabilities.context_tokens.toLocaleString(i18n.language),
              })
            : t("models.catalog.longestFromCatalog"),
        },
      ]
    : [];
  return (
    <SidePanel title={found.name}>
      {!made || (tests.length === 0 && !untested) ? (
        <div className="grid gap-3">
          {choosesFormat(account.connection_type, found.kind) && (
            <Field label={t("models.catalog.format")} hint={t("models.catalog.formatHint")}>
              {(control) => (
                <select
                  {...control}
                  className="h-9 rounded-md border bg-background px-3 text-sm"
                  value={speaks}
                  disabled={Boolean(made)}
                  onChange={(e) => setSpeaks(e.target.value as Speaks)}
                >
                  {(["openai", "anthropic"] as const).map((s) => (
                    <option key={s} value={s}>
                      {t(`models.catalog.formats.${s}`)}
                    </option>
                  ))}
                </select>
              )}
            </Field>
          )}
          <Field label={t("models.catalog.place")} hint={t("models.catalog.placeHint")}>
            {(control) => (
              <select
                {...control}
                className="h-9 rounded-md border bg-background px-3 text-sm"
                value={chosenPlace}
                onChange={(e) => setPlace(e.target.value)}
              >
                {(places.data?.items ?? []).map((p) => (
                  <option key={p.code} value={p.code}>
                    {p.description}
                  </option>
                ))}
              </select>
            )}
          </Field>
          <FormMessage error={tryIt.error ?? places.error} />
          <div>
            <Button variant="main" onClick={() => tryIt.mutate()} disabled={tryIt.isPending || !chosenPlace}>
              {t("models.catalog.testNow")}
            </Button>
          </div>
        </div>
      ) : (
        <form
          className="grid gap-5"
          onSubmit={(e) => {
            e.preventDefault();
            finish.mutate();
          }}
        >
          <div className="grid gap-2">
            <p className="text-sm text-muted-foreground">
              {t("models.catalog.tried", { seconds: Math.max(1, Math.round(took / 1000)) })}
            </p>
            <ul className="grid gap-2 text-sm">
              {checks.map((c) => (
                <li
                  key={c.key}
                  className="flex items-center justify-between gap-3 border-b pb-2 last:border-b-0"
                >
                  <span className="flex items-center gap-2">
                    {c.ok ? <Check aria-hidden className="size-4" /> : <X aria-hidden className="size-4" />}
                    {c.label}
                  </span>
                  <span className="text-muted-foreground">{c.text}</span>
                </li>
              ))}
            </ul>
          </div>
          {approved ? (
            <p className="text-sm">
              {t("models.catalog.priceExists", {
                price: priceText(approved.lines).input ?? "",
              })}
            </p>
          ) : setsPrices ? (
            <PriceFields value={price} onChange={setPrice} hint={t("models.catalog.priceHint")} />
          ) : (
            <p className="text-sm">{t("models.catalog.priceByFinance")}</p>
          )}
          <fieldset className="grid gap-2">
            <legend className="mb-1 text-sm font-medium">{t("models.catalog.whoFirst")}</legend>
            <label className="flex cursor-pointer items-start gap-3 rounded-md border p-3 text-sm has-checked:border-foreground">
              <input
                type="radio"
                name="who"
                className="mt-0.5 size-4 accent-current"
                checked={preview}
                onChange={() => setWho("preview")}
              />
              <span className="grid">
                <span className="font-medium">{t("models.catalog.stateChoices.preview.name")}</span>
                <span className="text-muted-foreground">{t("models.catalog.previewText")}</span>
              </span>
            </label>
            {preview &&
              projects.map((p) => (
                <label
                  key={p.id}
                  className="flex cursor-pointer items-center gap-3 rounded-md border p-3 ps-8 text-sm"
                >
                  <input
                    type="checkbox"
                    className="size-4 accent-current"
                    checked={picked.includes(p.id)}
                    onChange={(e) =>
                      setPicked(e.target.checked ? [...picked, p.id] : picked.filter((x) => x !== p.id))
                    }
                  />
                  {p.name}
                </label>
              ))}
            <label className="flex cursor-pointer items-start gap-3 rounded-md border p-3 text-sm has-checked:border-foreground">
              <input
                type="radio"
                name="who"
                className="mt-0.5 size-4 accent-current"
                checked={who === "enabled"}
                onChange={() => setWho("enabled")}
              />
              <span className="grid">
                <span className="font-medium">{t("models.catalog.everyone")}</span>
                <span className="text-muted-foreground">{t("models.catalog.everyoneText")}</span>
              </span>
            </label>
          </fieldset>
          {waiting && (
            <p role="status" className="rounded-md border p-3 text-sm">
              {t("models.catalog.addedWaiting")}
            </p>
          )}
          <FormMessage error={finish.error} />
          <div className="flex gap-2">
            <Button type="submit" variant="main" disabled={finish.isPending || waiting}>
              {preview ? t("models.catalog.addAsPreview") : t("models.catalog.addForEveryone")}
            </Button>
            <Link
              to="/organizations/$org/$page"
              params={{ org: org.id, page: "models" }}
              className="inline-flex h-9 items-center rounded-md border px-4 text-sm font-medium"
            >
              {waiting ? t("common.close") : t("common.cancel")}
            </Link>
          </div>
        </form>
      )}
    </SidePanel>
  );
}
