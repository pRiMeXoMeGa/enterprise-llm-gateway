import { useMutation, useQuery } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import { type FormEvent, useId, useState } from "react";
import { useTranslation } from "react-i18next";
import { ApiFailure, api, call, callVersioned, type Schemas } from "@/api/client";
import { everyPage, type Me, type Organization, refreshOrg } from "@/api/queries";
import { useConfirmed } from "@/components/confirm";
import { type Column, DataTable } from "@/components/data-table";
import { Badge, PageHeader, SidePanel } from "@/components/page";
import { Empty, Failed, FormMessage, Loading, NoData } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { localDay } from "@/lib/dates";
import { splitAddress } from "@/lib/provider-address";
import { ModelsInRegion } from "@/pages/catalog";
import { PersonChoice } from "@/pages/projects";

export type Account = Schemas["Account"];
type Tab = "models" | "accounts" | "prices";

/** The providers in the order of the design. Only some connect in this release; the others are shown, but
 * cannot be chosen yet. `own` marks a server of our own on the private network. */
export const CHOICES = [
  { key: "openai", code: "openai", connection: "openai", own: false, ready: true },
  { key: "anthropic", code: "anthropic", connection: "anthropic", own: false, ready: false },
  { key: "azureFoundry", code: "azure-foundry", connection: "azure_foundry", own: false, ready: false },
  { key: "bedrock", code: "amazon-bedrock", connection: "bedrock", own: false, ready: false },
  { key: "sagemaker", code: "amazon-sagemaker", connection: "sagemaker", own: false, ready: false },
  { key: "ownServer", code: "own-server", connection: "openai_compatible", own: true, ready: true },
  { key: "testModel", code: "test-model", connection: "test_model", own: true, ready: true },
] as const;
type Choice = (typeof CHOICES)[number];

const inOrg = (org: string) => ({ organization_id: org });
const page = (cursor: string | undefined) => ({ limit: 200, ...(cursor ? { cursor } : {}) });

/** The organization's provider accounts; only for people who may read them. */
export function useAccounts(org: string, enabled = true) {
  return useQuery({
    queryKey: ["org", org, "accounts"],
    enabled,
    queryFn: () =>
      everyPage((cursor) =>
        call(
          api.GET("/organizations/{organization_id}/accounts", {
            params: { path: inOrg(org), query: page(cursor) },
          }),
        ),
      ),
  });
}

/** Whether a secret is due to be changed: from its reminder day on. */
export const isDue = (account: Account, today = localDay(new Date())) =>
  !!account.current_secret?.rotate_by && account.current_secret.rotate_by <= today;

/** The state of an account, in one word, as the list shows it. */
export function stateOf(account: Account): "notAllowed" | "failed" | "off" | "due" | "working" {
  if (!account.allowed_here) return "notAllowed";
  if (account.status !== "active") return account.current_secret?.last_test_ok === false ? "failed" : "off";
  return isDue(account) ? "due" : "working";
}

export function ModelsPage({ me, org }: { me: NonNullable<Me>; org: Organization }) {
  const { t } = useTranslation();
  const tabs = useId();
  const reads = org.permissions.includes("providers.read");
  const [tab, setTab] = useState<Tab>(reads ? "accounts" : "models");
  const tabButton = (key: Tab) => (
    <button
      key={key}
      type="button"
      role="tab"
      id={`${tabs}-${key}`}
      aria-selected={tab === key}
      aria-controls={tab === key ? `${tabs}-panel` : undefined}
      onClick={() => setTab(key)}
      className="-mb-px border-b-2 border-transparent px-1 py-2 text-sm font-medium aria-selected:border-foreground"
    >
      {t(`models.tabs.${key}`)}
    </button>
  );
  const [adding, setAdding] = useState(false);
  const mayAdd = org.permissions.includes("providers.manage");
  return (
    <div className="grid gap-6">
      <PageHeader
        title={t("models.title")}
        text={t("models.intro")}
        actions={
          mayAdd &&
          tab === "accounts" && (
            <Button variant="main" onClick={() => setAdding(true)}>
              <Plus aria-hidden />
              {t("models.addAccount")}
            </Button>
          )
        }
      />
      <div role="tablist" className="flex gap-6 border-b">
        {(["models", "accounts", "prices"] as const).filter((k) => k !== "accounts" || reads).map(tabButton)}
      </div>
      <div role="tabpanel" id={`${tabs}-panel`} aria-labelledby={`${tabs}-${tab}`}>
        {tab === "accounts" ? (
          <ProviderAccounts org={org} />
        ) : tab === "models" ? (
          <ModelsInRegion org={org} />
        ) : (
          <div className="grid gap-1">
            <p className="font-medium">{t("states.comingTitle")}</p>
            <p className="text-sm text-muted-foreground">{t("states.comingText")}</p>
          </div>
        )}
      </div>
      {mayAdd && <AddAccount me={me} org={org} open={adding} onOpenChange={setAdding} />}
    </div>
  );
}

function ProviderAccounts({ org }: { org: Organization }) {
  const { t, i18n } = useTranslation();
  const accounts = useAccounts(org.id);
  const [chosen, setChosen] = useState<string | null>(null);
  if (accounts.isPending) return <Loading />;
  if (accounts.isError) return <Failed error={accounts.error} onRetry={() => void accounts.refetch()} />;
  if (accounts.data.length === 0)
    return (
      <Empty title={t("models.noAccounts")}>
        {org.permissions.includes("providers.manage") && t("models.noAccountsText")}
      </Empty>
    );
  const today = new Date();
  const changed = (a: Account) => {
    const at = a.current_secret?.created_at;
    if (!at) return <NoData />;
    const day = new Date(at);
    const days = Math.max(0, Math.floor((today.getTime() - day.getTime()) / 86_400_000));
    return (
      <span className="grid">
        <span>{day.toLocaleDateString(i18n.language, { month: "short", day: "numeric" })}</span>
        <span className="text-muted-foreground">{t("models.daysAgo", { count: days })}</span>
      </span>
    );
  };
  const columns: Column<Account>[] = [
    {
      key: "account",
      title: t("models.columns.account"),
      cell: (a) => (
        <button
          type="button"
          className="grid text-start"
          aria-pressed={chosen === a.id}
          onClick={() => setChosen(chosen === a.id ? null : a.id)}
        >
          <span className="font-medium underline-offset-4 hover:underline">{a.name}</span>
          <span className="text-muted-foreground">{a.endpoint_host}</span>
        </button>
      ),
    },
    {
      key: "secret",
      title: t("models.columns.secret"),
      cell: (a) =>
        a.current_secret?.last_four ? (
          <span className="font-mono">{t("models.endsIn", { last: a.current_secret.last_four })}</span>
        ) : a.sign_in_method === "private_network" ? (
          t("models.noKey")
        ) : (
          <NoData />
        ),
    },
    { key: "changed", title: t("models.columns.changed"), cell: changed },
    { key: "used", title: t("models.columns.usedBy"), cell: () => <NoData /> },
    {
      key: "state",
      title: t("models.columns.state"),
      cell: (a) => {
        const state = stateOf(a);
        return (
          <Badge tone={state === "working" ? "good" : state === "notAllowed" ? "stop" : "quiet"}>
            {t(`models.states.${state}`)}
          </Badge>
        );
      },
    },
  ];
  const selected = accounts.data.find((a) => a.id === chosen);
  return (
    <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,24rem)]">
      <DataTable
        rows={accounts.data}
        columns={columns}
        rowKey={(a) => a.id}
        caption={t("models.tabs.accounts")}
      />
      {selected && (
        <AccountPanel key={selected.id} org={org} account={selected} onClose={() => setChosen(null)} />
      )}
    </div>
  );
}

/** One account: test it, switch it on or off, and change its secret in three moves. */
function AccountPanel({
  org,
  account,
  onClose,
}: {
  org: Organization;
  account: Account;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const [confirmed, confirmDialog] = useConfirmed();
  const [secret, setSecret] = useState("");
  const path = { ...inOrg(org.id), account_id: account.id };
  const refresh = () => refreshOrg(org.id, "accounts");
  const test = useMutation({
    mutationFn: () =>
      call(api.POST("/organizations/{organization_id}/accounts/{account_id}/test", { params: { path } })),
    onSettled: refresh,
  });
  const switchTo = useMutation({
    mutationFn: (status: "active" | "disabled") =>
      confirmed(async () => {
        const now = await callVersioned(
          api.GET("/organizations/{organization_id}/accounts/{account_id}", { params: { path } }),
        );
        return call(
          api.PATCH("/organizations/{organization_id}/accounts/{account_id}", {
            params: { path, header: { "If-Match": now.etag } },
            body: { status },
          }),
        );
      }),
    onSettled: refresh,
  });
  const save = useMutation({
    mutationFn: () =>
      confirmed(() =>
        call(
          api.POST("/organizations/{organization_id}/accounts/{account_id}/credentials", {
            params: { path },
            body: { secret },
          }),
        ),
      ),
    onSuccess: () => {
      setSecret("");
      return refresh();
    },
  });
  const manages = org.permissions.includes("providers.manage");
  const changesSecrets =
    org.permissions.includes("credentials.manage") && account.sign_in_method === "api_key";
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (secret) save.mutate();
  };
  const moves = ["test", "switch", "remove"] as const;
  return (
    <SidePanel title={changesSecrets ? t("models.changeSecret", { name: account.name }) : account.name}>
      {changesSecrets && <p className="text-sm text-muted-foreground">{t("models.changeSecretText")}</p>}
      {manages && (
        <div className="grid gap-2">
          <div className="flex flex-wrap gap-2">
            <Button onClick={() => test.mutate()} disabled={test.isPending}>
              {t("models.test")}
            </Button>
            {account.status === "active" ? (
              <Button onClick={() => switchTo.mutate("disabled")} disabled={switchTo.isPending}>
                {t("models.switchOff")}
              </Button>
            ) : (
              <Button
                onClick={() => switchTo.mutate("active")}
                disabled={switchTo.isPending || !account.allowed_here}
              >
                {t("models.switchOn")}
              </Button>
            )}
          </div>
          {test.data && (
            <p role="status" className="text-sm">
              {test.data.is_working ? t("models.testWorked") : t("models.testFailed")}
            </p>
          )}
          {!account.allowed_here && (
            <p className="text-sm text-muted-foreground">{t("models.notAllowedText")}</p>
          )}
          <FormMessage error={test.error ?? switchTo.error} />
        </div>
      )}
      {changesSecrets && (
        <form onSubmit={submit} className="grid gap-4" noValidate>
          <Field label={t("models.newSecret")} hint={t("models.secretHint")}>
            {(control) => (
              <Input
                {...control}
                type="password"
                autoComplete="off"
                maxLength={4096}
                value={secret}
                onChange={(e) => setSecret(e.target.value)}
              />
            )}
          </Field>
          <ol className="grid gap-3">
            {moves.map((m, i) => (
              <li key={m} className="flex gap-3 text-sm">
                <span
                  aria-hidden
                  className="grid size-6 shrink-0 place-items-center rounded-full border text-xs"
                >
                  {i + 1}
                </span>
                <span className="grid">
                  <span className="font-medium">{t(`models.moves.${m}.name`)}</span>
                  <span className="text-muted-foreground">{t(`models.moves.${m}.text`)}</span>
                </span>
              </li>
            ))}
          </ol>
          <FormMessage error={save.error} />
          {save.isSuccess && (
            <p role="status" className="text-sm">
              {t("models.secretChanged")}
            </p>
          )}
          <div className="flex gap-2">
            <Button type="submit" variant="main" disabled={!secret || save.isPending}>
              {t("models.testAndSwitch")}
            </Button>
            <Button onClick={onClose}>{t("common.cancel")}</Button>
          </div>
          <p className="text-sm text-muted-foreground">{t("models.askedForCode")}</p>
        </form>
      )}
      {!changesSecrets && (
        <Button className="justify-self-start" onClick={onClose}>
          {t("common.close")}
        </Button>
      )}
      {confirmDialog}
    </SidePanel>
  );
}

const STARTING_ADDRESS: Partial<Record<Choice["key"], string>> = { testModel: "http://test-model:8010/v1" };

function AddAccount({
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
  const [confirmed, confirmDialog] = useConfirmed();
  const empty = { choice: "openai" as Choice["key"], name: "", owner: me.user.id, address: "", secret: "" };
  const [v, setV] = useState(empty);
  const [tried, setTried] = useState(false);
  const [savedOff, setSavedOff] = useState(false);
  const choice = CHOICES.find((c) => c.key === v.choice) ?? CHOICES[0];
  const address = splitAddress(v.address);
  const isTestModel = choice.key === "testModel"; // it needs no key
  const keyless = isTestModel || (choice.own && !v.secret);
  const needsSecret = !choice.own;
  const providers = useQuery({
    queryKey: ["org", org.id, "provider-choices"],
    enabled: open,
    queryFn: () =>
      everyPage((cursor) =>
        call(
          api.GET("/organizations/{organization_id}/providers", {
            params: { path: inOrg(org.id), query: page(cursor) },
          }),
        ),
      ),
  });
  const create = useMutation({
    mutationFn: async () => {
      const provider = providers.data?.find((p) => p.code === choice.code);
      if (!provider || !address) throw new ApiFailure(0, "unknown");
      // One subscription for each provider, made with the first account.
      const subscriptions = await everyPage((cursor) =>
        call(
          api.GET("/organizations/{organization_id}/subscriptions", {
            params: { path: inOrg(org.id), query: page(cursor) },
          }),
        ),
      );
      const subscription =
        subscriptions.find((s) => s.provider_id === provider.id) ??
        (await call(
          api.POST("/organizations/{organization_id}/subscriptions", {
            params: { path: inOrg(org.id) },
            body: { provider_id: provider.id, name: provider.name },
          }),
        ));
      return confirmed(() =>
        call(
          api.POST("/organizations/{organization_id}/accounts", {
            params: { path: inOrg(org.id) },
            body: {
              subscription_id: subscription.id,
              name: v.name.trim(),
              connection_type: choice.connection,
              sign_in_method: keyless ? "private_network" : "api_key",
              is_self_hosted: choice.own,
              ...address,
              owner_id: v.owner,
              ...(keyless ? {} : { secret: v.secret }),
            },
          }),
        ),
      );
    },
    onSuccess: (made) => {
      setV(empty);
      setTried(false);
      setSavedOff(made.status !== "active");
      if (made.status === "active") onOpenChange(false);
      return refreshOrg(org.id, "accounts");
    },
  });
  const refusedParam = create.error instanceof ApiFailure ? create.error.param : undefined;
  const addressError =
    refusedParam === "endpoint_host"
      ? t("models.addressRefused")
      : refusedParam === "plain_http"
        ? t("models.plainRefused")
        : tried && !address
          ? t("models.addressNeeded")
          : undefined;
  const submit = (e: FormEvent) => {
    e.preventDefault();
    setTried(true);
    setSavedOff(false);
    if (v.name.trim() && v.owner && address && (!needsSecret || v.secret)) create.mutate();
  };
  const pick = (key: Choice["key"]) =>
    setV({ ...v, choice: key, address: STARTING_ADDRESS[key] ?? "", secret: "" });
  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title={t("models.addTitle")}
      description={t("models.addText")}
    >
      <form onSubmit={submit} className="grid gap-4" noValidate>
        <fieldset className="grid gap-2">
          <legend className="mb-1 text-sm font-medium">{t("models.provider")}</legend>
          <div className="grid gap-2 sm:grid-cols-3">
            {CHOICES.map((c) => (
              <label
                key={c.key}
                className="flex cursor-pointer items-center gap-2 rounded-md border p-3 text-sm has-checked:border-foreground has-disabled:cursor-not-allowed has-disabled:opacity-60"
              >
                <input
                  type="radio"
                  name="provider"
                  className="size-4 accent-current"
                  checked={v.choice === c.key}
                  disabled={!c.ready}
                  onChange={() => pick(c.key)}
                />
                <span className="grid">
                  <span>{t(`models.providers.${c.key}`)}</span>
                  {!c.ready && (
                    <span className="text-xs text-muted-foreground">{t("models.comesLater")}</span>
                  )}
                </span>
              </label>
            ))}
          </div>
        </fieldset>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label={t("common.name")} error={tried && !v.name.trim() ? t("common.required") : undefined}>
            {(control) => (
              <Input
                {...control}
                maxLength={200}
                value={v.name}
                onChange={(e) => setV({ ...v, name: e.target.value })}
              />
            )}
          </Field>
          <PersonChoice
            org={org}
            label={t("models.owner")}
            value={v.owner}
            onChange={(owner) => setV({ ...v, owner })}
          />
        </div>
        <Field
          label={t("models.address")}
          hint={choice.own ? t("models.ownAddressHint") : t("models.addressHint")}
          error={addressError}
        >
          {(control) => (
            <Input
              {...control}
              inputMode="url"
              autoComplete="off"
              maxLength={500}
              value={v.address}
              onChange={(e) => setV({ ...v, address: e.target.value })}
            />
          )}
        </Field>
        {!isTestModel && (
          <Field
            label={choice.own ? t("models.secretOptional") : t("models.secret")}
            hint={t("models.secretHintShort")}
            error={tried && needsSecret && !v.secret ? t("common.required") : undefined}
          >
            {(control) => (
              <Input
                {...control}
                type="password"
                autoComplete="off"
                maxLength={4096}
                value={v.secret}
                onChange={(e) => setV({ ...v, secret: e.target.value })}
              />
            )}
          </Field>
        )}
        <p className="rounded-md bg-muted p-3 text-sm">{t("models.firstCall")}</p>
        {savedOff && (
          <p role="status" className="rounded-md border p-3 text-sm">
            {t("models.savedOff")}
          </p>
        )}
        {!addressError && <FormMessage error={create.error ?? providers.error} />}
        <div className="flex gap-2">
          <Button type="submit" variant="main" disabled={create.isPending || !providers.data}>
            {t("models.testAndSave")}
          </Button>
          <Button onClick={() => onOpenChange(false)}>
            {savedOff ? t("common.close") : t("common.cancel")}
          </Button>
        </div>
      </form>
      {confirmDialog}
    </Dialog>
  );
}
