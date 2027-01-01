import { useMutation, useQuery } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, call, type Schemas } from "@/api/client";
import { everyPage, queryClient } from "@/api/queries";
import { useConfirmed } from "@/components/confirm";
import { type Column, DataTable } from "@/components/data-table";
import { Badge, PageHeader, Section } from "@/components/page";
import { Empty, Failed, FormMessage, Loading } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";

// The platform owner's part of the catalog: which models the region knows, and which of them each company may
// use. Prices come in a later step.
type CatalogModel = Schemas["Model"];
const page = (cursor: string | undefined) => ({ limit: 200, ...(cursor ? { cursor } : {}) });
const KINDS = ["chat", "embedding"] as const;
const selectStyle = "h-9 rounded-md border bg-background px-3 text-sm";

function useRegionCatalog() {
  return useQuery({
    queryKey: ["catalog"],
    queryFn: () => everyPage((cursor) => call(api.GET("/models", { params: { query: page(cursor) } }))),
  });
}

export function RegionModelsPage() {
  const { t } = useTranslation();
  const catalog = useRegionCatalog();
  const providers = useQuery({
    queryKey: ["region", "providers"],
    queryFn: () =>
      everyPage((cursor) => call(api.GET("/region/providers", { params: { query: page(cursor) } }))),
  });
  if (catalog.isPending || providers.isPending) return <Loading />;
  const failed = catalog.error ?? providers.error;
  if (failed) return <Failed error={failed} onRetry={() => void catalog.refetch()} />;
  const names = new Map((providers.data ?? []).map((p) => [p.id, p.name]));
  const columns: Column<CatalogModel>[] = [
    {
      key: "model",
      title: t("regionModels.model"),
      cell: (m) => (
        <span className="grid">
          <span className="font-medium">{m.name}</span>
          <span className="text-muted-foreground">{names.get(m.provider_id) ?? m.made_by}</span>
        </span>
      ),
    },
    { key: "kind", title: t("regionModels.kind"), cell: (m) => t(`regionModels.kinds.${m.kind as "chat"}`) },
    {
      key: "state",
      title: t("regionModels.state"),
      cell: (m) => (
        <Badge tone={m.lifecycle === "retired" ? "stop" : "quiet"}>
          {t(`regionModels.lifecycle.${m.lifecycle}`)}
        </Badge>
      ),
    },
  ];
  return (
    <div className="grid gap-6">
      <PageHeader title={t("menu.regionModels")} text={t("regionModels.intro")} />
      <Section title={t("regionModels.catalog")} text={t("regionModels.catalogText")}>
        <DataTable
          rows={catalog.data ?? []}
          columns={columns}
          rowKey={(m) => m.id}
          caption={t("regionModels.catalog")}
        />
        <AddToCatalog providers={providers.data ?? []} />
      </Section>
      <Section title={t("regionModels.companies")} text={t("regionModels.companiesText")}>
        <CompanyModels models={catalog.data ?? []} />
      </Section>
    </div>
  );
}

function AddToCatalog({ providers }: { providers: { id: string; name: string }[] }) {
  const { t } = useTranslation();
  const empty = {
    provider: providers[0]?.id ?? "",
    name: "",
    madeBy: "",
    kind: "chat" as (typeof KINDS)[number],
  };
  const [v, setV] = useState(empty);
  const [tried, setTried] = useState(false);
  const add = useMutation({
    mutationFn: () =>
      call(
        api.POST("/region/models", {
          body: {
            provider_id: v.provider,
            name: v.name.trim(),
            made_by: v.madeBy.trim(),
            kind: v.kind,
            // Each embedding model makes its own kind of numbers, unless the provider says otherwise.
            ...(v.kind === "embedding" ? { vector_space: v.name.trim() } : {}),
          },
        }),
      ),
    onSuccess: async () => {
      setV(empty);
      setTried(false);
      await queryClient.invalidateQueries({ queryKey: ["catalog"] });
    },
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    setTried(true);
    if (v.name.trim() && v.madeBy.trim() && v.provider) add.mutate();
  };
  const required = (value: string) => (tried && !value.trim() ? t("common.required") : undefined);
  return (
    <form onSubmit={submit} className="grid gap-4 rounded-lg border p-4" noValidate>
      <h3 className="font-medium">{t("regionModels.add")}</h3>
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label={t("regionModels.provider")}>
          {(control) => (
            <select
              {...control}
              className={selectStyle}
              value={v.provider}
              onChange={(e) => setV({ ...v, provider: e.target.value })}
            >
              {providers.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
          )}
        </Field>
        <Field label={t("regionModels.kind")}>
          {(control) => (
            <select
              {...control}
              className={selectStyle}
              value={v.kind}
              onChange={(e) => setV({ ...v, kind: e.target.value as (typeof KINDS)[number] })}
            >
              {KINDS.map((k) => (
                <option key={k} value={k}>
                  {t(`regionModels.kinds.${k}`)}
                </option>
              ))}
            </select>
          )}
        </Field>
        <Field label={t("regionModels.name")} hint={t("regionModels.nameHint")} error={required(v.name)}>
          {(control) => (
            <Input
              {...control}
              maxLength={200}
              autoComplete="off"
              value={v.name}
              onChange={(e) => setV({ ...v, name: e.target.value })}
            />
          )}
        </Field>
        <Field label={t("regionModels.madeBy")} error={required(v.madeBy)}>
          {(control) => (
            <Input
              {...control}
              maxLength={200}
              value={v.madeBy}
              onChange={(e) => setV({ ...v, madeBy: e.target.value })}
            />
          )}
        </Field>
      </div>
      <FormMessage error={add.error} />
      <div>
        <Button type="submit" variant="main" disabled={add.isPending}>
          {t("regionModels.addButton")}
        </Button>
      </div>
    </form>
  );
}

function CompanyModels({ models }: { models: CatalogModel[] }) {
  const { t } = useTranslation();
  const organizations = useQuery({
    queryKey: ["region", "organizations"],
    queryFn: async () => ({
      items: await everyPage((cursor) =>
        call(api.GET("/region/organizations", { params: { query: page(cursor) } })),
      ),
    }),
  });
  const [chosenOrg, setChosenOrg] = useState("");
  const org = chosenOrg || organizations.data?.items[0]?.id || "";
  if (organizations.isPending) return <Loading />;
  if (organizations.isError) return <Failed error={organizations.error} />;
  if (!org) return <Empty title={t("regionModels.noCompanies")} />;
  return (
    <div className="grid gap-4">
      <Field label={t("regionModels.company")}>
        {(control) => (
          <select
            {...control}
            className={selectStyle}
            value={org}
            onChange={(e) => setChosenOrg(e.target.value)}
          >
            {organizations.data.items.map((o) => (
              <option key={o.id} value={o.id}>
                {o.name}
              </option>
            ))}
          </select>
        )}
      </Field>
      <AllowedList key={org} org={org} models={models} />
    </div>
  );
}

function AllowedList({ org, models }: { org: string; models: CatalogModel[] }) {
  const { t } = useTranslation();
  const [confirmed, confirmDialog] = useConfirmed();
  const allowed = useQuery({
    queryKey: ["region", "organization-models", org],
    queryFn: () =>
      everyPage((cursor) =>
        call(
          api.GET("/region/organizations/{organization_id}/models", {
            params: { path: { organization_id: org }, query: page(cursor) },
          }),
        ),
      ),
  });
  const [picked, setPicked] = useState<Set<string> | null>(null);
  const shown = picked ?? new Set((allowed.data ?? []).map((m) => m.model_id));
  const save = useMutation({
    mutationFn: () =>
      confirmed(() =>
        call(
          api.PUT("/region/organizations/{organization_id}/models", {
            params: { path: { organization_id: org } },
            body: [...shown],
          }),
        ),
      ),
    onSuccess: async () => {
      setPicked(null);
      await queryClient.invalidateQueries({ queryKey: ["region", "organization-models", org] });
    },
  });
  if (allowed.isPending) return <Loading />;
  if (allowed.isError) return <Failed error={allowed.error} onRetry={() => void allowed.refetch()} />;
  const toggle = (id: string, on: boolean) => {
    const next = new Set(shown);
    if (on) next.add(id);
    else next.delete(id);
    setPicked(next);
  };
  return (
    <form
      className="grid gap-3"
      onSubmit={(e) => {
        e.preventDefault();
        save.mutate();
      }}
    >
      <fieldset className="grid gap-2">
        <legend className="mb-1 text-sm font-medium">{t("regionModels.mayUse")}</legend>
        {models.map((m) => (
          <label key={m.id} className="flex cursor-pointer items-center gap-3 rounded-md border p-3 text-sm">
            <input
              type="checkbox"
              className="size-4 accent-current"
              checked={shown.has(m.id)}
              onChange={(e) => toggle(m.id, e.target.checked)}
            />
            {m.name}
          </label>
        ))}
      </fieldset>
      {save.isSuccess && !picked && (
        <p role="status" className="text-sm">
          {t("regionModels.saved")}
        </p>
      )}
      <FormMessage error={save.error} />
      <div>
        <Button type="submit" variant="main" disabled={save.isPending || !picked}>
          {t("common.save")}
        </Button>
      </div>
      {confirmDialog}
    </form>
  );
}
