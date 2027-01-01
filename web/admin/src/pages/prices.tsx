import { useMutation, useQuery } from "@tanstack/react-query";
import { Download, Upload } from "lucide-react";
import { type FormEvent, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, call, type Schemas } from "@/api/client";
import { everyPage, type Me, type Organization, refreshOrg, useMemberNames } from "@/api/queries";
import { useConfirmed } from "@/components/confirm";
import { type Column, DataTable } from "@/components/data-table";
import { Empty, Failed, FormMessage, Loading } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { dollars, NO_PRICE, priceFor, priceLines, priceText, type TypedPrice } from "@/lib/model-state";
import { PriceFields, useCatalog } from "@/pages/catalog";

type Price = Schemas["Price"];
type PricePage = { items: Price[]; next_cursor: string | null };
type Estimate = Schemas["CostEstimate"];
type Allowed = Schemas["OrganizationModel"];

const inOrg = (org: string) => ({ organization_id: org });
const page = (cursor: string | undefined) => ({ limit: 200, ...(cursor ? { cursor } : {}) });
const WHOLE = /^[0-9]{1,12}$/;

function useAllPrices(org: Organization) {
  return useQuery({
    queryKey: ["org", org.id, "prices", "all"],
    queryFn: () =>
      everyPage(
        (cursor) =>
          // The list can also come as a CSV file; asked for plainly it is JSON.
          call(
            api.GET("/organizations/{organization_id}/prices", {
              params: { path: inOrg(org.id), query: page(cursor) },
            }),
          ) as Promise<PricePage>,
      ),
  });
}

function useAllowed(org: Organization) {
  return useQuery({
    queryKey: ["org", org.id, "allowed-models"],
    enabled: org.permissions.includes("models.read"),
    queryFn: () =>
      everyPage((cursor) =>
        call(
          api.GET("/organizations/{organization_id}/allowed-models", {
            params: { path: inOrg(org.id), query: page(cursor) },
          }),
        ),
      ),
  });
}

/** The Prices tab: the prices in force, those waiting for a second person, and what a model would cost. */
export function PricesTab({ me, org }: { me: NonNullable<Me>; org: Organization }) {
  const { t, i18n } = useTranslation();
  const prices = useAllPrices(org);
  const catalog = useCatalog();
  const allowed = useAllowed(org);
  const [changing, setChanging] = useState(false);
  const [earlier, setEarlier] = useState(false);
  if (prices.isPending || catalog.isPending || allowed.isPending) return <Loading />;
  const failed = prices.error ?? catalog.error ?? allowed.error;
  if (failed) return <Failed error={failed} onRetry={() => void prices.refetch()} />;
  const names = new Map((catalog.data ?? []).map((m) => [m.id, m.name]));
  const all = prices.data ?? [];
  const now = new Date().toISOString();
  const models = (allowed.data ?? []).map((a: Allowed) => a.model_id);
  const current = models.flatMap((id) => {
    const found = priceFor(all, id, now);
    return found ? [found] : [];
  });
  const day = (at: string | undefined) => (at ? new Date(at).toLocaleDateString(i18n.language) : "");
  const cell = (p: Price, unit: string) => {
    const line = (p.lines ?? []).find((l) => l.unit === unit && (l.from_input_tokens ?? 0) === 0);
    return line ? dollars(line.usd_per_million) : t("prices.none");
  };
  const columns: Column<Price>[] = [
    { key: "model", title: t("prices.columns.model"), cell: (p) => names.get(p.model_id) ?? "" },
    { key: "input", title: t("prices.columns.input"), cell: (p) => cell(p, "input_token") },
    {
      key: "cached",
      title: t("prices.columns.cached"),
      cell: (p) => cell(p, "cached_input_token"),
      secondary: true,
    },
    { key: "output", title: t("prices.columns.output"), cell: (p) => cell(p, "output_token") },
    {
      key: "since",
      title: t("prices.columns.since"),
      cell: (p) => day(p.valid_during.from),
      secondary: true,
    },
  ];
  const mayChange = org.permissions.includes("prices.manage");
  const waiting = all.filter((p) => p.status === "proposed" && p.organization_id);
  return (
    <div className="grid gap-6">
      <div className="flex flex-wrap justify-end gap-2">
        <Button onClick={() => setEarlier(true)}>{t("prices.earlier")}</Button>
        <ExportButton org={org} />
        {mayChange && <ImportButton org={org} />}
      </div>
      <div className="grid gap-6 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <div className="grid content-start gap-6">
          <section className="grid gap-3 rounded-lg border p-4">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div className="grid gap-1">
                <h2 className="font-semibold">{t("prices.title")}</h2>
                <p className="text-sm text-muted-foreground">{t("prices.intro")}</p>
              </div>
              {mayChange && models.length > 0 && (
                <Button onClick={() => setChanging(true)}>{t("prices.change")}</Button>
              )}
            </div>
            {current.length === 0 ? (
              <Empty title={t("prices.noPrices")}>{t("prices.noPricesText")}</Empty>
            ) : (
              <DataTable rows={current} columns={columns} rowKey={(p) => p.id} caption={t("prices.title")} />
            )}
          </section>
          <Waiting me={me} org={org} waiting={waiting} all={all} names={names} />
        </div>
        <Calculator
          org={org}
          models={current.map((p) => ({ id: p.model_id, name: names.get(p.model_id) ?? "" }))}
        />
      </div>
      {mayChange && (
        <ChangePrice
          org={org}
          open={changing}
          onOpenChange={setChanging}
          models={models.map((id) => ({ id, name: names.get(id) ?? "" }))}
          all={all}
        />
      )}
      <Earlier open={earlier} onOpenChange={setEarlier} all={all} names={names} />
    </div>
  );
}

function Waiting({
  me,
  org,
  waiting,
  all,
  names,
}: {
  me: NonNullable<Me>;
  org: Organization;
  waiting: Price[];
  all: Price[];
  names: Map<string, string>;
}) {
  const { t, i18n } = useTranslation();
  const people = useMemberNames(org).data ?? [];
  const [confirmed, confirmDialog] = useConfirmed();
  const [declining, setDeclining] = useState<string | null>(null);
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
  const mayDecide = org.permissions.includes("prices.manage");
  const shown = (p: Price) => {
    const text = priceText(p.lines);
    return text.output
      ? t("models.catalog.priceInOut", { input: text.input, output: text.output })
      : t("models.catalog.priceIn", { input: text.input });
  };
  return (
    <section className="grid gap-3 rounded-lg border p-4">
      <h2 className="font-semibold">{t("prices.waiting")}</h2>
      {waiting.length === 0 ? (
        <p className="text-sm text-muted-foreground">{t("prices.nothingWaiting")}</p>
      ) : (
        waiting.map((p) => {
          const start = p.valid_during.from ?? new Date().toISOString();
          const before = priceFor(all, p.model_id, start);
          const who = people.find((n) => n.user_id === p.proposed_by)?.display_name ?? t("prices.someone");
          const day = new Date(start).toLocaleDateString(i18n.language);
          return (
            <div key={p.id} className="grid gap-3 border-t pt-3 first:border-t-0 first:pt-0">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="grid gap-1 text-sm">
                  <span className="font-medium">{names.get(p.model_id)}</span>
                  <span>
                    {before
                      ? t("prices.fromTo", { before: shown(before), after: shown(p), day, who })
                      : t("prices.firstPrice", { after: shown(p), day, who })}
                  </span>
                  <span className="text-muted-foreground">{p.source}</span>
                </div>
                {mayDecide && (
                  <div className="flex gap-2">
                    {p.proposed_by !== me.user.id && (
                      <Button
                        variant="main"
                        onClick={() => approve.mutate(p.id)}
                        disabled={approve.isPending}
                      >
                        {t("models.catalog.approve")}
                      </Button>
                    )}
                    <Button onClick={() => setDeclining(p.id)}>
                      {p.proposed_by === me.user.id ? t("prices.takeBack") : t("prices.decline")}
                    </Button>
                  </div>
                )}
              </div>
              {p.proposed_by === me.user.id && (
                <p className="text-sm text-muted-foreground">{t("models.catalog.ownProposal")}</p>
              )}
              <p className="rounded-md bg-muted p-3 text-sm">{t("prices.keepOld", { day })}</p>
            </div>
          );
        })
      )}
      <FormMessage error={approve.error} />
      <Decline org={org} price={declining} onDone={() => setDeclining(null)} />
      {confirmDialog}
    </section>
  );
}

function Decline({ org, price, onDone }: { org: Organization; price: string | null; onDone: () => void }) {
  const { t } = useTranslation();
  const [reason, setReason] = useState("");
  const [tried, setTried] = useState(false);
  const decline = useMutation({
    mutationFn: (id: string) =>
      call(
        api.POST("/organizations/{organization_id}/prices/{price_id}/decline", {
          params: { path: { organization_id: org.id, price_id: id } },
          body: { reason: reason.trim() },
        }),
      ),
    onSuccess: async () => {
      await refreshOrg(org.id, "prices");
      setReason("");
      setTried(false);
      onDone();
    },
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    setTried(true);
    if (price && reason.trim()) decline.mutate(price);
  };
  return (
    <Dialog open={price !== null} onOpenChange={(open) => !open && onDone()} title={t("prices.declineTitle")}>
      <form onSubmit={submit} className="grid gap-4" noValidate>
        <Field label={t("prices.reason")} error={tried && !reason.trim() ? t("common.required") : undefined}>
          {(control) => (
            <Input {...control} maxLength={300} value={reason} onChange={(e) => setReason(e.target.value)} />
          )}
        </Field>
        <FormMessage error={decline.error} />
        <div className="flex gap-2">
          <Button type="submit" variant="main" disabled={decline.isPending}>
            {t("prices.decline")}
          </Button>
          <Button type="button" onClick={onDone}>
            {t("common.cancel")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

/** What one request, and a day of them, would cost. The server works it out, exactly. */
function Calculator({ org, models }: { org: Organization; models: { id: string; name: string }[] }) {
  const { t } = useTranslation();
  const [chosen, setChosen] = useState<string | null>(null);
  const [requests, setRequests] = useState("5000");
  const [tokensIn, setTokensIn] = useState("1200");
  const [tokensOut, setTokensOut] = useState("300");
  const model = chosen ?? models[0]?.id;
  const ready = [requests, tokensIn, tokensOut].every((v) => WHOLE.test(v.trim())) && Number(requests) > 0;
  const estimate = useQuery({
    queryKey: ["org", org.id, "prices", "estimate", model, requests, tokensIn, tokensOut],
    enabled: Boolean(model) && ready,
    queryFn: () =>
      call(
        api.POST("/organizations/{organization_id}/cost-estimate", {
          params: { path: inOrg(org.id) },
          body: {
            model_id: model ?? "",
            service_tier: "standard",
            requests: Number(requests.trim()),
            quantities: { input_token: tokensIn.trim(), output_token: tokensOut.trim() },
          },
        }),
      ) as Promise<Estimate>,
  });
  const found = estimate.data;
  const lineOf = (unit: string) => found?.lines.find((l) => l.unit === unit);
  return (
    <section className="grid content-start gap-4 rounded-lg border p-4">
      <div className="grid gap-1">
        <h2 className="font-semibold">{t("prices.calculator")}</h2>
        <p className="text-sm text-muted-foreground">{t("prices.calculatorText")}</p>
      </div>
      {models.length === 0 ? (
        <p className="text-sm text-muted-foreground">{t("prices.nothingToTry")}</p>
      ) : (
        <>
          <fieldset className="flex flex-wrap gap-2">
            <legend className="sr-only">{t("prices.columns.model")}</legend>
            {models.map((m) => (
              <label
                key={m.id}
                className="flex min-h-11 cursor-pointer items-center gap-2 rounded-md border px-3 text-sm has-[:checked]:border-foreground"
              >
                <input
                  type="radio"
                  name="calculator-model"
                  className="size-4 accent-current"
                  checked={model === m.id}
                  onChange={() => setChosen(m.id)}
                />
                {m.name}
              </label>
            ))}
          </fieldset>
          <Field label={t("prices.requestsADay")}>
            {(control) => (
              <Input
                {...control}
                inputMode="numeric"
                value={requests}
                onChange={(e) => setRequests(e.target.value)}
              />
            )}
          </Field>
          <div className="grid grid-cols-2 gap-3">
            <Field label={t("prices.tokensIn")}>
              {(control) => (
                <Input
                  {...control}
                  inputMode="numeric"
                  value={tokensIn}
                  onChange={(e) => setTokensIn(e.target.value)}
                />
              )}
            </Field>
            <Field label={t("prices.tokensOut")}>
              {(control) => (
                <Input
                  {...control}
                  inputMode="numeric"
                  value={tokensOut}
                  onChange={(e) => setTokensOut(e.target.value)}
                />
              )}
            </Field>
          </div>
          {!ready && <p className="text-sm text-destructive">{t("prices.wholeNumbers")}</p>}
          <FormMessage error={estimate.error} />
          {found && (
            <dl className="grid gap-2 border-t pt-3 text-sm" aria-live="polite">
              <div className="flex justify-between gap-3">
                <dt>{t("prices.columns.input")}</dt>
                <dd>
                  {lineOf("input_token") ? dollars(lineOf("input_token")?.cost_usd ?? "0") : t("prices.none")}
                </dd>
              </div>
              <div className="flex justify-between gap-3">
                <dt>{t("prices.columns.output")}</dt>
                <dd>
                  {lineOf("output_token")
                    ? dollars(lineOf("output_token")?.cost_usd ?? "0")
                    : t("prices.none")}
                </dd>
              </div>
              <div className="flex justify-between gap-3 font-semibold">
                <dt>{t("prices.aDay")}</dt>
                <dd>{found.total_usd ? dollars(found.total_usd) : t("prices.unknown")}</dd>
              </div>
              {found.display_total && (
                <div className="flex justify-between gap-3 text-muted-foreground">
                  <dt>{found.currency}</dt>
                  <dd>{t("prices.about", { amount: found.display_total, currency: found.currency })}</dd>
                </div>
              )}
              {found.unpriced_units.length > 0 && (
                <p className="text-muted-foreground">{t("prices.unpriced")}</p>
              )}
            </dl>
          )}
        </>
      )}
    </section>
  );
}

/** Proposing a price of one million tokens, from a date. A second person must approve it. */
function ChangePrice({
  org,
  open,
  onOpenChange,
  models,
  all,
}: {
  org: Organization;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  models: { id: string; name: string }[];
  all: Price[];
}) {
  const { t } = useTranslation();
  const [model, setModel] = useState("");
  const [price, setPrice] = useState<TypedPrice>(NO_PRICE);
  const [starts, setStarts] = useState("");
  const [source, setSource] = useState("");
  const [tried, setTried] = useState(false);
  const chosen = model || models[0]?.id || "";
  const now = priceFor(all, chosen, new Date().toISOString());
  const today = new Date().toLocaleDateString("en-CA"); // the yyyy-mm-dd a date field takes, in local time
  const propose = useMutation({
    mutationFn: () =>
      call(
        api.POST("/organizations/{organization_id}/prices", {
          params: { path: inOrg(org.id) },
          body: {
            model_id: chosen,
            source: source.trim(),
            lines: priceLines(price),
            // A price of today starts when it is approved; a later one at the start of its day, here.
            valid_during:
              starts && starts > today ? { from: new Date(`${starts}T00:00:00`).toISOString() } : {},
          },
        }),
      ),
    onSuccess: async () => {
      await refreshOrg(org.id, "prices");
      setPrice(NO_PRICE);
      setSource("");
      setStarts("");
      setTried(false);
      onOpenChange(false);
    },
  });
  const noInput = !price.input.trim();
  const submit = (e: FormEvent) => {
    e.preventDefault();
    setTried(true);
    if (!noInput && source.trim() && (!starts || starts >= today)) propose.mutate();
  };
  const nowText = now ? priceText(now.lines).input : null;
  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title={t("prices.change")}
      description={t("prices.changeText")}
    >
      <form onSubmit={submit} className="grid gap-4" noValidate>
        <Field label={t("prices.columns.model")}>
          {(control) => (
            <select
              {...control}
              className="h-11 rounded-md border bg-background px-3 text-sm sm:h-9"
              value={chosen}
              onChange={(e) => setModel(e.target.value)}
            >
              {models.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.name}
                </option>
              ))}
            </select>
          )}
        </Field>
        <PriceFields
          value={price}
          onChange={setPrice}
          hint={nowText ? t("prices.now", { price: nowText }) : t("models.catalog.priceHint")}
        />
        {tried && noInput && <p className="text-sm text-destructive">{t("models.catalog.priceNeeded")}</p>}
        <Field
          label={t("prices.startsOn")}
          hint={t("prices.startsOnHint")}
          error={tried && starts && starts < today ? t("prices.notInThePast") : undefined}
        >
          {(control) => (
            <Input
              {...control}
              type="date"
              min={today}
              value={starts}
              onChange={(e) => setStarts(e.target.value)}
            />
          )}
        </Field>
        <Field label={t("prices.reason")} error={tried && !source.trim() ? t("common.required") : undefined}>
          {(control) => (
            <Input {...control} maxLength={300} value={source} onChange={(e) => setSource(e.target.value)} />
          )}
        </Field>
        <FormMessage error={propose.error} />
        <div className="flex gap-2">
          <Button type="submit" variant="main" disabled={propose.isPending}>
            {t("prices.askApproval")}
          </Button>
          <Button type="button" onClick={() => onOpenChange(false)}>
            {t("common.cancel")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

/** Every approved price, with its dates: old prices never change, so this is the price history. */
function Earlier({
  open,
  onOpenChange,
  all,
  names,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  all: Price[];
  names: Map<string, string>;
}) {
  const { t, i18n } = useTranslation();
  const day = (at: string | null | undefined) => (at ? new Date(at).toLocaleDateString(i18n.language) : "");
  const rows = all
    .filter((p) => p.status === "approved")
    .sort((a, b) => Date.parse(b.valid_during.from ?? "") - Date.parse(a.valid_during.from ?? ""));
  const columns: Column<Price>[] = [
    { key: "model", title: t("prices.columns.model"), cell: (p) => names.get(p.model_id) ?? "" },
    {
      key: "price",
      title: t("prices.columns.price"),
      cell: (p) => {
        const text = priceText(p.lines);
        return text.output
          ? t("models.catalog.priceInOut", { input: text.input, output: text.output })
          : t("models.catalog.priceIn", { input: text.input });
      },
    },
    {
      key: "when",
      title: t("prices.columns.when"),
      cell: (p) =>
        p.valid_during.until
          ? t("prices.between", { from: day(p.valid_during.from), until: day(p.valid_during.until) })
          : t("prices.sinceDay", { from: day(p.valid_during.from) }),
      secondary: true,
    },
    {
      key: "kind",
      title: t("prices.columns.kind"),
      cell: (p) => (p.organization_id ? t("prices.contract") : t("prices.public")),
      secondary: true,
    },
  ];
  return (
    <Dialog open={open} onOpenChange={onOpenChange} title={t("prices.earlier")} className="sm:max-w-3xl">
      {rows.length === 0 ? (
        <p className="text-sm text-muted-foreground">{t("prices.noPrices")}</p>
      ) : (
        <DataTable rows={rows} columns={columns} rowKey={(p) => p.id} caption={t("prices.earlier")} />
      )}
    </Dialog>
  );
}

function ExportButton({ org }: { org: Organization }) {
  const { t } = useTranslation();
  const exportFile = useMutation({
    mutationFn: async () => {
      const answer = await fetch(`/api/v1/organizations/${org.id}/prices`, {
        headers: { Accept: "text/csv" },
        credentials: "same-origin",
      });
      if (!answer.ok) throw new Error("export");
      const link = document.createElement("a");
      link.href = URL.createObjectURL(await answer.blob());
      link.download = `prices-${new Date().toISOString().slice(0, 10)}.csv`;
      link.click();
      URL.revokeObjectURL(link.href);
    },
  });
  return (
    <div className="grid justify-items-end gap-1">
      <Button onClick={() => exportFile.mutate()} disabled={exportFile.isPending}>
        <Download aria-hidden />
        {t("prices.export")}
      </Button>
      {exportFile.isError && <p className="text-sm text-destructive">{t("prices.exportFailed")}</p>}
    </div>
  );
}

/** A file of prices is only proposed: a second person still approves each one. */
function ImportButton({ org }: { org: Organization }) {
  const { t } = useTranslation();
  const picker = useRef<HTMLInputElement>(null);
  const [done, setDone] = useState<number | null>(null);
  const importFile = useMutation({
    mutationFn: async (file: File) =>
      call(
        api.POST("/organizations/{organization_id}/prices/import", {
          params: { path: inOrg(org.id) },
          body: await file.text(),
          bodySerializer: (text: string) => text,
          headers: { "Content-Type": "text/csv" },
        }),
      ) as Promise<{ items: Price[] }>,
    onSuccess: async (made) => {
      setDone(made.items.length);
      await refreshOrg(org.id, "prices");
    },
  });
  return (
    <div className="grid justify-items-end gap-1">
      <input
        ref={picker}
        type="file"
        accept=".csv,text/csv"
        className="sr-only"
        tabIndex={-1}
        aria-label={t("prices.import")}
        onChange={(e) => {
          const file = e.target.files?.[0];
          if (file) importFile.mutate(file);
          e.target.value = "";
        }}
      />
      <Button onClick={() => picker.current?.click()} disabled={importFile.isPending}>
        <Upload aria-hidden />
        {t("prices.import")}
      </Button>
      {done !== null && <p className="text-sm">{t("prices.imported", { count: done })}</p>}
      <FormMessage error={importFile.error} />
    </div>
  );
}
