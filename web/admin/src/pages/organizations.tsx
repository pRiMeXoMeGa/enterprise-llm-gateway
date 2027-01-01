import { useMutation, useQuery } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, call } from "@/api/client";
import { everyPage, type OrganizationRecord, queryClient } from "@/api/queries";
import { useConfirmed } from "@/components/confirm";
import { DataTable } from "@/components/data-table";
import { Badge, PageHeader, SidePanel } from "@/components/page";
import { Empty, Failed, FormMessage, Loading, NoData } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { budgetUsed, isMoney, showMoney } from "@/lib/money";

const startOfMonth = () => {
  const now = new Date();
  return new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), 1)).toISOString();
};

/** A short name for addresses, made from the name: lower case, digits and single dashes. */
export function slugOf(name: string): string {
  return name
    .normalize("NFKD")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 60)
    .replace(/-+$/g, "");
}

export function OrganizationsPage() {
  const { t, i18n } = useTranslation();
  const [acting, setActing] = useState<{ org: OrganizationRecord; to: "suspend" | "restore" } | null>(null);
  const organizations = useQuery({
    queryKey: ["region", "organizations"],
    queryFn: async () => ({
      items: await everyPage((cursor) =>
        call(
          api.GET("/region/organizations", {
            params: { query: { limit: 200, ...(cursor ? { cursor } : {}) } },
          }),
        ),
      ),
    }),
  });
  const totals = useQuery({
    queryKey: ["region", "totals"],
    queryFn: () =>
      call(
        api.GET("/region/organization-totals", {
          params: { query: { from: startOfMonth(), until: new Date().toISOString() } },
        }),
      ),
  });
  const totalOf = (id: string) => totals.data?.find((x) => x.organization_id === id);
  const month = new Intl.DateTimeFormat(i18n.language, { month: "long", year: "numeric" }).format(new Date());
  const rows = organizations.data?.items ?? [];
  return (
    <div className="grid gap-6">
      <PageHeader title={t("organizations.title")} text={t("organizations.intro")} />
      <div className="grid gap-6 lg:grid-cols-[1fr_22rem]">
        <div className="grid content-start gap-3">
          <p className="text-sm text-muted-foreground">{t("organizations.month", { month })}</p>
          {organizations.isPending ? (
            <Loading />
          ) : organizations.isError ? (
            <Failed error={organizations.error} onRetry={() => void organizations.refetch()} />
          ) : rows.length === 0 ? (
            <Empty title={t("organizations.none")}>{t("organizations.noneText")}</Empty>
          ) : (
            <DataTable
              caption={t("organizations.title")}
              rows={rows}
              rowKey={(o) => o.id}
              columns={[
                {
                  key: "name",
                  title: t("organizations.name"),
                  cell: (o) => <span className="font-medium">{o.name}</span>,
                },
                {
                  key: "people",
                  title: t("organizations.people"),
                  cell: (o) => totalOf(o.id)?.people ?? <NoData />,
                },
                {
                  key: "requests",
                  title: t("projects.numbers.requests"),
                  cell: (o) => totalOf(o.id)?.requests ?? <NoData />,
                },
                {
                  key: "cost",
                  title: t("projects.numbers.cost"),
                  cell: (o) => {
                    const total = totalOf(o.id);
                    return total ? showMoney(total.cost_usd, i18n.language) : <NoData />;
                  },
                },
                {
                  key: "used",
                  title: t("projects.numbers.used"),
                  cell: (o) => {
                    const total = totalOf(o.id);
                    const used = total ? budgetUsed(total.cost_usd, total.monthly_budget_usd) : null;
                    return used === null
                      ? t("projects.noBudget")
                      : t("organizations.percent", { value: used });
                  },
                },
                {
                  key: "state",
                  title: t("organizations.state"),
                  cell: (o) => (
                    <Badge tone={o.status === "active" ? "good" : "stop"}>
                      {t(`organizations.states.${o.status}`)}
                    </Badge>
                  ),
                },
              ]}
              actions={(o) =>
                o.status === "active" ? (
                  <Button variant="ghost" onClick={() => setActing({ org: o, to: "suspend" })}>
                    {t("organizations.suspend", { name: o.name })}
                  </Button>
                ) : o.status === "suspended" ? (
                  <Button variant="ghost" onClick={() => setActing({ org: o, to: "restore" })}>
                    {t("organizations.restore", { name: o.name })}
                  </Button>
                ) : null
              }
            />
          )}
        </div>
        <div className="grid content-start gap-6">
          <NewOrganization />
          {rows.length > 0 && <FinanceAdmins organizations={rows.filter((o) => o.status === "active")} />}
        </div>
      </div>
      {acting && <SuspendOrRestore {...acting} onDone={() => setActing(null)} />}
    </div>
  );
}

/** Only a platform owner gives the finance admin role, and a platform owner belongs to no company, so the role is
 * given here. */
function FinanceAdmins({ organizations }: { organizations: OrganizationRecord[] }) {
  const { t } = useTranslation();
  const [confirmed, confirmDialog] = useConfirmed();
  const [org, setOrg] = useState(organizations[0]?.id ?? "");
  const [person, setPerson] = useState("");
  const people = useQuery({
    queryKey: ["region", "member-names", org],
    enabled: Boolean(org),
    queryFn: () =>
      everyPage((cursor) =>
        call(
          api.GET("/organizations/{organization_id}/member-names", {
            params: { path: { organization_id: org }, query: { limit: 200, ...(cursor ? { cursor } : {}) } },
          }),
        ),
      ),
  });
  const give = useMutation({
    mutationFn: () =>
      confirmed(() =>
        call(
          api.POST("/organizations/{organization_id}/role-assignments", {
            params: { path: { organization_id: org } },
            body: { user_id: person, role_code: "finance_admin" },
          }),
        ),
      ),
  });
  const name = people.data?.find((p) => p.user_id === person)?.display_name ?? "";
  const selectStyle = "h-9 rounded-md border bg-background px-3 text-sm";
  return (
    <SidePanel title={t("organizations.finance")}>
      <p className="text-sm text-muted-foreground">{t("organizations.financeText")}</p>
      <form
        className="grid gap-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (person) give.mutate();
        }}
      >
        <Field label={t("organizations.company")}>
          {(control) => (
            <select
              {...control}
              className={selectStyle}
              value={org}
              onChange={(e) => {
                setOrg(e.target.value);
                setPerson("");
                give.reset();
              }}
            >
              {organizations.map((o) => (
                <option key={o.id} value={o.id}>
                  {o.name}
                </option>
              ))}
            </select>
          )}
        </Field>
        <Field label={t("organizations.person")}>
          {(control) => (
            <select
              {...control}
              className={selectStyle}
              value={person}
              onChange={(e) => {
                setPerson(e.target.value);
                give.reset();
              }}
            >
              <option value="">{t("organizations.choosePerson")}</option>
              {(people.data ?? []).map((p) => (
                <option key={p.user_id} value={p.user_id}>
                  {p.display_name}
                </option>
              ))}
            </select>
          )}
        </Field>
        {give.isSuccess && (
          <p role="status" className="text-sm">
            {t("organizations.madeFinance", { name })}
          </p>
        )}
        <FormMessage error={give.error ?? people.error} />
        <div>
          <Button type="submit" disabled={!person || give.isPending}>
            {t("organizations.makeFinance")}
          </Button>
        </div>
      </form>
      {confirmDialog}
    </SidePanel>
  );
}

function NewOrganization() {
  const { t } = useTranslation();
  const [confirmed, confirmDialog] = useConfirmed();
  const empty = { name: "", email: "", budget: "" };
  const [values, setValues] = useState(empty);
  const [tried, setTried] = useState(false);
  const slug = slugOf(values.name);
  const create = useMutation({
    mutationFn: () =>
      confirmed(() =>
        call(
          api.POST("/region/organizations", {
            body: {
              name: values.name.trim(),
              slug,
              first_admin_email: values.email.trim(),
              ...(values.budget.trim() ? { monthly_budget_usd: values.budget.trim() } : {}),
            },
          }),
        ),
      ),
    onSuccess: () => {
      setValues(empty);
      setTried(false);
      return queryClient.invalidateQueries({ queryKey: ["region"] });
    },
  });
  const problems = {
    name: values.name.trim() && slug ? undefined : t("common.required"),
    email: /^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(values.email.trim()) ? undefined : t("organizations.emailWrong"),
    budget: !values.budget.trim() || isMoney(values.budget) ? undefined : t("organizations.budgetWrong"),
  };
  const submit = (e: FormEvent) => {
    e.preventDefault();
    setTried(true);
    if (!problems.name && !problems.email && !problems.budget) create.mutate();
  };
  return (
    <SidePanel title={t("organizations.new")}>
      <p className="text-sm text-muted-foreground">{t("organizations.newText")}</p>
      <form onSubmit={submit} className="grid gap-4" noValidate>
        <Field label={t("organizations.name")} error={tried ? problems.name : undefined}>
          {(control) => (
            <Input
              {...control}
              maxLength={200}
              value={values.name}
              onChange={(e) => setValues({ ...values, name: e.target.value })}
            />
          )}
        </Field>
        <Field
          label={t("organizations.firstAdmin")}
          hint={t("organizations.firstAdminHint")}
          error={tried ? problems.email : undefined}
        >
          {(control) => (
            <Input
              {...control}
              type="email"
              autoComplete="off"
              value={values.email}
              onChange={(e) => setValues({ ...values, email: e.target.value })}
            />
          )}
        </Field>
        <Field
          label={t("organizations.budget")}
          hint={t("organizations.budgetHint")}
          error={tried ? problems.budget : undefined}
        >
          {(control) => (
            <Input
              {...control}
              inputMode="decimal"
              value={values.budget}
              onChange={(e) => setValues({ ...values, budget: e.target.value })}
            />
          )}
        </Field>
        <FormMessage error={create.error} />
        {create.isSuccess && (
          <p role="status" className="text-sm">
            {t("organizations.created", { name: create.data.name })}
          </p>
        )}
        <div>
          <Button type="submit" variant="main" disabled={create.isPending}>
            {t("organizations.create")}
          </Button>
        </div>
        <p className="text-sm text-muted-foreground">{t("organizations.noPrompts")}</p>
      </form>
      {confirmDialog}
    </SidePanel>
  );
}

/** Says who is affected before a stop, and asks for the reason that the audit log keeps. */
function SuspendOrRestore({
  org,
  to,
  onDone,
}: {
  org: OrganizationRecord;
  to: "suspend" | "restore";
  onDone: () => void;
}) {
  const { t } = useTranslation();
  const [confirmed, confirmDialog] = useConfirmed();
  const [reason, setReason] = useState("");
  const act = useMutation({
    mutationFn: () =>
      confirmed(() =>
        call(
          to === "suspend"
            ? api.POST("/region/organizations/{organization_id}/suspend", {
                params: { path: { organization_id: org.id } },
                body: { reason: reason.trim() },
              })
            : api.POST("/region/organizations/{organization_id}/restore", {
                params: { path: { organization_id: org.id } },
                body: { reason: reason.trim() },
              }),
        ),
      ),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["region"] });
      onDone();
    },
  });
  return (
    <Dialog
      open
      onOpenChange={(open) => !open && onDone()}
      title={t(`organizations.${to}Title`, { name: org.name })}
      description={t(`organizations.${to}Text`)}
    >
      <form
        className="grid gap-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (reason.trim()) act.mutate();
        }}
      >
        <Field label={t("common.reason")} hint={t("people.reasonHint")}>
          {(control) => (
            <Input
              {...control}
              required
              maxLength={500}
              value={reason}
              onChange={(e) => setReason(e.target.value)}
            />
          )}
        </Field>
        <FormMessage error={act.error} />
        <div className="flex gap-2">
          <Button type="submit" variant={to === "suspend" ? "stop" : "main"} disabled={act.isPending}>
            {t(`organizations.${to}Now`)}
          </Button>
          <Button onClick={onDone}>{t("common.cancel")}</Button>
        </div>
      </form>
      {confirmDialog}
    </Dialog>
  );
}
